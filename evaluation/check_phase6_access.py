"""Check roles and private documents end to end on a scratch database.

Creates its own database on the DATABASE_URL server and drops it afterwards. The language model is replaced
by a stub that records the context it receives, so no Groq quota is used.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import secrets
import shutil
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict

from app.config import ROOT, Settings

SECRET = "ZEBRA-7741"
PUBLIC_TEXT = "Chính sách bảo hành công khai: thời hạn bảo hành sản phẩm là 24 tháng."
PRIVATE_TEXT = f"Chính sách bảo hành nội bộ: mã duyệt thời hạn bảo hành sản phẩm là {SECRET}."
QUESTION = "Thời hạn bảo hành sản phẩm là bao lâu?"


def lockout(client, auth, repo, checks: dict) -> None:
    """Five wrong passwords are tolerated and the sixth locks the account."""
    password = secrets.token_urlsafe(24)
    accounts = {"lock.user": "User", "lock.admin": "Admin", "lock.parallel": "User"}
    for name, role in accounts.items():
        auth.users.create(name, password, role)

    def attempt(name, value):
        return client.post("/v1/auth/login", json={"username": name, "password": value})

    def wrong(name, times):
        return [attempt(name, "wrong").status_code for _ in range(times)] == [401] * times

    for name in ("lock.user", "lock.admin"):
        checks[f"{name}_success_resets"] = (wrong(name, 5) and attempt(name, password).status_code == 200
                                            and wrong(name, 5) and attempt(name, password).status_code == 200)
        token = attempt(name, password).json()["access_token"]
        wrong(name, 6)
        locked = attempt(name, password)
        unknown = attempt("lock.nobody", password)
        checks[f"{name}_sixth_failure_locks"] = locked.status_code == 401
        checks[f"{name}_lock_not_revealed"] = (
            {**locked.json()["error"], "trace_id": ""} == {**unknown.json()["error"], "trace_id": ""})
        checks[f"{name}_session_kept"] = client.get(
            "/v1/documents", headers={"Authorization": "Bearer " + token}).status_code == 200
        with repo.connect() as conn:
            conn.execute("UPDATE users SET locked_at=now()-interval '14 minutes' WHERE username=%s", (name,))
        early = attempt(name, password).status_code
        with repo.connect() as conn:
            conn.execute("UPDATE users SET locked_at=now()-interval '16 minutes' WHERE username=%s", (name,))
        late = attempt(name, password).status_code
        checks[f"{name}_lock_duration"] = (early, late) == (401, 200 if name == "lock.admin" else 401)
    auth.users.unlock(auth.users.id_of("lock.user"))
    checks["unlock_restores_login"] = attempt("lock.user", password).status_code == 200
    verified = []
    original = auth.hasher.verify

    class Recorder:
        def verify(self, digest, value):
            verified.append(digest != auth.DUMMY_HASH)
            return original(digest, value)

    with patch.object(auth, "hasher", Recorder()), ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: attempt("lock.parallel", "wrong"), range(24)))
    checks["parallel_guesses_limited_to_six"] = sum(verified) == 6


def code_of(response) -> str:
    return response.json()["error"]["code"]


def accounts(client, checks: dict, admin: dict, login, passwords: dict) -> None:
    """Manage accounts through the API, including the last-Admin rule."""
    from app import auth

    first, second = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    body = {"username": "Managed", "password": first, "role": "User"}
    created = client.post("/v1/users", json=body, headers=admin)
    user = created.json()
    path = f"/v1/users/{user['id']}"
    checks["account_created"] = created.status_code == 201 and user["username"] == "managed"
    checks["account_hides_secrets"] = not {"password_hash", "password", "token_version"} & set(user)
    checks["duplicate_username_409"] = code_of(client.post("/v1/users", json=body, headers=admin)) == "USERNAME_TAKEN"
    passwords["managed"] = first
    token = login("managed")
    checks["role_change_is_immediate"] = (
        client.get("/v1/users", headers=token).status_code == 403
        and client.patch(path, json={"role": "Admin"}, headers=admin).status_code == 200
        and client.get("/v1/users", headers=token).status_code == 200
        and client.patch(path, json={"role": "User"}, headers=admin).status_code == 200
        and client.get("/v1/users", headers=token).status_code == 403)
    wrong = client.post("/v1/auth/change-password", json={"current_password": "x", "new_password": second},
                        headers=token)
    changed = client.post("/v1/auth/change-password", json={"current_password": first, "new_password": second},
                          headers=token)
    fresh = {"Authorization": "Bearer " + changed.json()["access_token"]}
    checks["change_password"] = (wrong.json()["error"]["fields"][0]["field"] == "current_password"
                                 and client.get("/v1/documents", headers=token).status_code == 401
                                 and client.get("/v1/documents", headers=fresh).status_code == 200)
    for _ in range(6):
        client.post("/v1/auth/change-password", json={"current_password": "x", "new_password": first}, headers=fresh)
    locked = {row["username"]: row["locked"] for row in client.get("/v1/users", headers=admin).json()}
    opened = client.post(path + "/unlock", headers=admin).json()
    checks["change_password_guesses_lock"] = locked["managed"] and not opened["locked"]
    client.post(path + "/reset-password", json={"password": first}, headers=admin).raise_for_status()
    checks["reset_password"] = (client.get("/v1/documents", headers=fresh).status_code == 401
                                and client.get("/v1/documents", headers=login("managed")).status_code == 200)
    token = login("managed")
    client.patch(path, json={"active": False}, headers=admin).raise_for_status()
    checks["deactivate_revokes"] = client.get("/v1/documents", headers=token).status_code == 401
    checks["missing_account_404"] = client.post("/v1/users/none/unlock", headers=admin).status_code == 404

    # Two Admins removing each other at the same moment must leave one of them.
    rows = client.get("/v1/users", headers=admin).json()
    admins = {row["username"]: row["id"] for row in rows if row["role"] == "Admin"}
    client.patch(f"/v1/users/{admins.pop('lock.admin')}", json={"role": "User"}, headers=admin).raise_for_status()
    outcomes = []
    for _ in range(5):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda item: client.patch(f"/v1/users/{item}", json={"role": "User"},
                                                              headers=admin), admins.values()))
        outcomes.append(sorted(response.status_code for response in results))
        remaining = [row for row in auth.users.list(200, 0) if row["role"] == "Admin" and row["active"]]
        outcomes.append(len(remaining))
        for item in admins.values():
            auth.users.update(item, "Admin", True)
    checks["last_admin_kept"] = all(value == 1 for value in outcomes[1::2]) and all(
        value[0] == 200 and value[1] in (403, 409) for value in outcomes[0::2])


def visibility_changes(client, repo, checks: dict, document_id: str, admin, other_admin, reader) -> None:
    """Private to public needs a confirmation; the reverse applies at once. Ends with a private document."""
    path = f"/v1/documents/{document_id}"

    def readable():
        return client.get(path, headers=reader).status_code == 200

    def request():
        return client.post(path + "/publish-requests", headers=admin).json()["confirmation_id"]

    def confirm(action, confirmation, headers=admin):
        return client.post(f"{path}/{action}-confirmations", json={"confirmation_id": confirmation}, headers=headers)

    def patch_to(value):
        return client.patch(path, json={"visibility": value}, headers=admin)

    checks["publish_needs_confirmation"] = (code_of(patch_to("public")) == "PUBLISH_CONFIRMATION_REQUIRED"
                                            and not readable())
    first, spare = request(), request()
    checks["publish_bound_to_requester"] = confirm("publish", first, other_admin).status_code == 409
    deletion = client.post(path + "/delete-requests", headers=admin).json()["confirmation_id"]
    checks["confirmations_not_interchangeable"] = (confirm("delete", first).status_code == 409
                                                   and confirm("publish", deletion).status_code == 409
                                                   and not readable())
    checks["publish_confirmed"] = confirm("publish", first).json()["visibility"] == "public" and readable()
    checks["already_public_409"] = code_of(
        client.post(path + "/publish-requests", headers=admin)) == "DOCUMENT_ALREADY_PUBLIC"
    checks["private_is_immediate"] = patch_to("private").status_code == 200 and not readable()
    checks["old_publish_request_cancelled"] = confirm("publish", spare).status_code == 409 and not readable()
    expired = request()
    with repo.connect() as conn:
        conn.execute("UPDATE document_delete_requests SET expires_at=now()-interval '1 second' WHERE id=%s", (expired,))
    checks["publish_expires"] = confirm("publish", expired).status_code == 409 and not readable()


def run(pg_search: bool) -> dict:
    from fastapi.testclient import TestClient
    from app import auth
    from app.document_api import documents
    from app.main import app, pipeline

    checks = {}
    client = TestClient(app)
    passwords = {name: secrets.token_urlsafe(24) for name in ("admin1", "admin2", "reader")}
    for name, password in passwords.items():
        auth.users.create(name, password, "User" if name == "reader" else "Admin")

    def login(name):
        response = client.post("/v1/auth/login", json={"username": name, "password": passwords[name]})
        response.raise_for_status()
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    admin, other_admin, reader = (login(name) for name in ("admin1", "admin2", "reader"))

    def upload(text, visibility, headers):
        return client.post("/v1/documents", files={"file": (f"{visibility}.md", text.encode())},
                           data={"visibility": visibility}, headers=headers)

    # Ingestion and search share one loaded embedding model to keep the run short.
    with patch("app.documents.LocalModels", return_value=pipeline.local):
        public_id = upload(PUBLIC_TEXT, "public", admin).json()["id"]
        private_id = upload(PRIVATE_TEXT, "private", admin).json()["id"]
    checks["documents_ready"] = all(client.get(f"/v1/documents/{item}", headers=admin).json()["status"] == "ready"
                                    for item in (public_id, private_id))
    checks["no_token_401"] = client.get("/v1/documents").status_code == 401
    checks["user_upload_403"] = upload("x", "public", reader).status_code == 403
    checks["visibility_conflict_409"] = upload(PRIVATE_TEXT, "public", admin).status_code == 409
    checks["still_private"] = documents.get(private_id)["visibility"] == "private"

    def listed(headers, query=""):
        return {row["id"] for row in client.get("/v1/documents" + query, headers=headers).json()}

    checks["admin_lists_both"] = listed(admin) == {public_id, private_id}
    checks["user_lists_public"] = listed(reader) == {public_id} and listed(reader, "?visibility=private") == set()
    paths = ("", "/pages", "/original", "/assets", "/assets/none")
    checks["private_reads_404"] = all(
        client.get(f"/v1/documents/{private_id}{path}", headers=reader).status_code == 404 for path in paths)
    checks["admin_reads_private"] = SECRET in client.get(f"/v1/documents/{private_id}/pages", headers=admin).text

    sent = []

    def answer(messages):
        sent.append(json.dumps(messages, ensure_ascii=False))
        if len(messages) == 2 and "allowed_domains" in messages[1]["content"]:
            return '{"intent":"in_scope","language":"vi"}'
        with documents.repo.connect() as conn:
            ids = [row["id"] for row in conn.execute("SELECT id FROM chunks").fetchall() if row["id"] in sent[-1]]
        return json.dumps({"status": "answered", "source_ids": ids, "answer": "Theo tài liệu."}, ensure_ascii=False)

    async def complete(alias, messages, **options):
        if alias == "evidence_judge":
            sent.append(json.dumps(messages, ensure_ascii=False))
            return '{"claims":[{"claim":"x","verdict":"supported","source_ids":["S1"]}]}'
        return answer(messages)

    async def stream_complete(alias, messages):
        yield answer(messages)

    def ask(path, headers, filters=None):
        sent.clear()
        response = client.post(path, json={"question": QUESTION, "filters": filters}, headers=headers)
        response.raise_for_status()
        return response.text + "".join(sent)

    leaks, admin_seen, public_seen = [], [], []
    with patch.object(pipeline.llm, "complete", complete), patch.object(pipeline.llm, "stream_complete",
                                                                         stream_complete):
        for backend in (["python_bm25", "pg_search"] if pg_search else ["python_bm25"]):
            pipeline.config["lexical_backend"] = backend
            # Streaming has two code paths: checked text, and live text when verification is off.
            for path, verify in (("/v1/query", True), ("/v1/query/stream", True), ("/v1/query/stream", False)):
                pipeline.verification["enabled"] = verify
                for filters in (None, {"document_ids": [private_id]}):
                    text = ask(path, reader, filters)
                    leaks.append(SECRET in text or private_id in text or "private.md" in text)
                    if filters:
                        checks.setdefault("private_filter_is_insufficient", True)
                        checks["private_filter_is_insufficient"] &= "insufficient_evidence" in text
                public_seen.append("24 tháng" in ask(path, reader))
                admin_seen.append(SECRET in ask(path, admin))
    checks["user_never_gets_private"] = not any(leaks)
    checks["user_gets_public"] = all(public_seen)
    checks["admin_gets_private"] = all(admin_seen)

    # Many private chunks closer to the query than the public one must not crowd it out.
    config = dict(pipeline.config, lexical_backend="python_bm25", dense_top_k=1)
    dimensions = config["embedding_dimensions"]
    near, far = [1.0] + [0.0] * (dimensions - 1), [0.0, 1.0] + [0.0] * (dimensions - 2)
    with documents.repo.connect() as conn:
        conn.execute("UPDATE chunks SET embedding=%s::vector WHERE document_id=%s", (json.dumps(far), public_id))
        with conn.cursor() as cursor:
            cursor.executemany("INSERT INTO chunks (id,document_id,content,embedding) VALUES (%s,%s,'-',%s::vector)",
                               [(str(uuid4()), private_id, json.dumps([1.0, i / 1e4] + near[2:])) for i in range(400)])
        conn.execute("ANALYZE chunks")
        name = conn.info.dbname
        conn.execute(f'ALTER DATABASE "{name}" SET enable_sort=off')
        conn.execute(f'ALTER DATABASE "{name}" SET enable_seqscan=off')
    dense_query = """SELECT c.id FROM chunks c JOIN documents d ON d.id=c.document_id
                     WHERE d.visibility=ANY(%s) ORDER BY c.embedding <=> %s::vector LIMIT 1"""
    with documents.repo.connect() as conn:
        plan = str(conn.execute("EXPLAIN " + dense_query, (["public"], json.dumps(near))).fetchall())
        without = conn.execute(dense_query, (["public"], json.dumps(near))).fetchall()
    # The question shares no words with the public text, so only the dense branch can find it.
    rows = documents.repo.retrieve("qqqq", near, config)
    checks["hnsw_index_used"] = "chunks_embedding_hnsw" in plan
    checks["hnsw_filter_keeps_public"] = [row["document_id"] for row in rows] == [public_id]
    rows_without_iterative_scan = len(without)

    visibility_changes(client, documents.repo, checks, private_id, admin, other_admin, reader)

    def confirm(headers, confirmation):
        return client.post(f"/v1/documents/{private_id}/delete-confirmations",
                           json={"confirmation_id": confirmation}, headers=headers).status_code

    checks["user_delete_403"] = client.post(f"/v1/documents/{private_id}/delete-requests",
                                            headers=reader).status_code == 403
    confirmation = client.post(f"/v1/documents/{private_id}/delete-requests", headers=admin).json()["confirmation_id"]
    checks["other_admin_confirm_409"] = confirm(other_admin, confirmation) == 409
    checks["requester_confirm_200"] = confirm(admin, confirmation) == 200
    checks["reuse_409"] = confirm(admin, confirmation) == 409

    lockout(client, auth, documents.repo, checks)
    accounts(client, checks, admin, login, passwords)

    auth.users.update(auth.users.id_of("reader"), None, False)
    checks["disabled_token_401"] = client.get("/v1/documents", headers=reader).status_code == 401
    passwords["admin2"] = secrets.token_urlsafe(24)
    auth.users.set_password(auth.users.id_of("admin2"), passwords["admin2"])
    checks["old_password_token_401"] = client.get("/v1/documents", headers=other_admin).status_code == 401
    checks["new_password_login"] = client.get("/v1/documents", headers=login("admin2")).status_code == 200

    with documents.repo.connect() as conn:
        audit = conn.execute("""SELECT action,outcome,count(*) AS total FROM audit_log
                                GROUP BY 1,2 ORDER BY 1,2""").fetchall()
    totals = {(row["action"], row["outcome"]): row["total"] for row in audit}
    checks["audit_complete"] = (totals.get(("document.upload", "success")) == 2
                                and totals.get(("document.delete_request", "success")) == 2
                                and totals.get(("document.publish_request", "success")) == 3
                                and totals.get(("document.publish", "success")) == 1
                                and totals.get(("document.make_private", "success")) == 1
                                and totals.get(("user.change_password", "success")) == 1
                                and totals.get(("document.delete", "success")) == 1
                                and totals.get(("document.read", "denied")) == len(paths) + 5  # Five more in visibility_changes.
                                and totals.get(("account.locked", "denied")) == 4
                                and totals.get(("POST /v1/documents", "denied")) == 1
                                and totals.get(("POST /v1/documents/{document_id}/delete-requests", "denied")) == 1)
    confirmation = client.post(f"/v1/documents/{public_id}/delete-requests", headers=admin).json()["confirmation_id"]
    client.post(f"/v1/documents/{public_id}/delete-confirmations", json={"confirmation_id": confirmation},
                headers=admin).raise_for_status()
    shutil.rmtree(documents.original_path("x", ".md").parent, ignore_errors=True)
    return {"checks": checks, "rows_without_iterative_scan": rows_without_iterative_scan,
            "audit": [dict(row) for row in audit]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pg-search", action="store_true")
    args = parser.parse_args()
    server = conninfo_to_dict(Settings().database_url)
    name = "phase6_access_" + uuid4().hex[:12]
    with psycopg.connect(**server, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    try:
        os.environ["DATABASE_URL"] = (f"postgresql://{server['user']}:{server['password']}@{server['host']}:"
                                      f"{server.get('port', 5432)}/{name}")
        os.environ["JWT_SECRET"] = secrets.token_hex(32)
        for _ in range(2):  # The second run checks that migrations are repeatable.
            subprocess.run([sys.executable, "-m", "app.migrate", *(["--pg-search"] if args.pg_search else [])],
                           check=True, stdout=subprocess.DEVNULL, cwd=ROOT)
        report = run(args.pg_search)
    finally:
        with psycopg.connect(**server, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    filename = "phase6_access_parade_results.json" if args.pg_search else "phase6_access_results.json"
    (ROOT / "evaluation" / filename).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not all(report["checks"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
