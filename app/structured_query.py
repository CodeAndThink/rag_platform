"""Answer questions about approved views: plan SQL, check it, compare it with the question, run it read-only
and verify the answer."""
import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import logging
import random
import re

import psycopg
from psycopg.rows import dict_row

from app.config import ROOT, Settings, load_config
from app.errors import ApiError
from app.language import detect
from app.pipeline import insufficient_message, real_line_breaks
from app.schemas import DataSource, StructuredResponse
from app.sql_guard import SCHEMA, UnsafeQuery, check

READER = "rag_structured_reader"
NUMBER = re.compile(r"\d+(?:[.,\u00a0\u202f ]\d{3})*(?:[.,]\d+)?")
EXCERPT_ROWS = 10


def readable(role: str) -> dict[str, dict]:
    """Datasets this role may query. A dataset without roles is for Admin only."""
    return {name: item for name, item in load_config("datasets.yaml")["datasets"].items()
            if role in item.get("roles", ["Admin"])}


def plain(value) -> str:
    if isinstance(value, datetime) and not (value.hour or value.minute or value.second):
        value = value.date()
    if isinstance(value, (Decimal, float)):
        text = f"{Decimal(str(value)):f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return value.isoformat() if isinstance(value, (date, datetime)) else "" if value is None else str(value)


def without_names(text: str, views: dict) -> str:
    """Replace technical view and column names with their descriptions."""
    names = {name: item["description"] for view, details in views.items()
             for name, item in ((view, details), *details["columns"].items()) if "_" in name}
    for name, label in names.items():
        text = re.sub(rf"(?:{SCHEMA}\.)?\b{re.escape(name)}\b", label, text)
    return text


def unknown_numbers(answer: str, context: str, rows: list[dict]) -> list[str]:
    """Numbers of three digits or more that appear in neither the result nor the question."""
    def digits(text: str) -> str:
        return re.sub(r"\D", "", text)

    known = {digits(item) for item in NUMBER.findall(context)} | set(re.findall(r"\d+", context))
    for row in rows:
        for value in row.values():
            if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
                known |= {digits(f"{Decimal(str(value)):.{places}f}") for places in (1, 2)} | {digits(plain(value))}
    return [item for item in NUMBER.findall(answer)
            if len(digits(item)) >= 3 and digits(item) not in known
            and not all(part in known for part in re.findall(r"\d+", item))]


class StructuredQuery:
    def __init__(self, llm, verifier, database_url: str | None = None):
        self.llm = llm
        self.verifier = verifier
        self.url = database_url or Settings().database_url

    def prompt(self, alias: str) -> str:
        return (ROOT / load_config("models.yaml")["models"][alias]["prompt"]).read_text(encoding="utf-8")

    def execute(self, sql: str, params: dict, limits: dict) -> list[dict]:
        """Run checked SQL as the read-only role, inside a read-only transaction."""
        with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5) as conn:
            conn.read_only = True
            conn.execute(f"SET LOCAL ROLE {READER}")
            conn.execute("SELECT set_config('statement_timeout', %s, true), set_config('search_path', '', true)",
                         (str(limits["statement_timeout_ms"]),))
            return conn.execute(sql, params).fetchall()

    async def execute_with_retry(self, sql: str, params: dict, limits: dict) -> list[dict]:
        """Retry connection problems only. Timeouts and refused queries would fail again."""
        retries = load_config("retrieval.yaml")["tool_max_retries"]
        for attempt in range(retries + 1):
            try:
                return await asyncio.to_thread(self.execute, sql, params, limits)
            except psycopg.errors.QueryCanceled:
                raise
            except psycopg.OperationalError:
                if attempt == retries:
                    raise
                logging.getLogger(__name__).warning("Structured query retry=%d", attempt + 1)
                await asyncio.sleep(min(0.2 * 2 ** attempt, 2) + random.random() / 10)

    async def ask(self, alias: str, content: dict) -> dict | None:
        raw = await self.llm.complete(alias, [
            {"role": "system", "content": self.prompt(alias)},
            {"role": "user", "content": json.dumps(content, ensure_ascii=False)}])
        try:
            result = json.loads(raw)
        except (ValueError, TypeError):
            return None
        return result if isinstance(result, dict) else None

    async def review(self, request: dict, plan: dict) -> None:
        """Refuse a query that measures something other than what was asked."""
        verdict = await self.ask("sql_reviewer", {
            **{key: request[key] for key in ("question", "notes", "schema")},
            "sql": plan["sql"], "params": plan.get("params") or {}}) or {}
        if verdict.get("matches") is not True:
            raise UnsafeQuery(f"the query does not answer the question: {str(verdict.get('problem', ''))[:300]}")

    async def query(self, question: str, name: str, role: str, trace_id: str) -> StructuredResponse:
        dataset = readable(role).get(name)
        if not dataset:  # The same answer for unknown and forbidden datasets.
            raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy bộ dữ liệu.")
        limits = load_config("datasets.yaml")["limits"]
        language = detect(question)

        def reply(status: str = "insufficient_evidence", answer: str = "", sources=()):
            return StructuredResponse(status=status, answer=answer or insufficient_message(language, structured=True),
                                      sources=list(sources), trace_id=trace_id)

        request = {"question": question, "question_language": language, "notes": dataset.get("notes", ""), "schema": {
            f"{SCHEMA}.{view}": item for view, item in dataset["views"].items()}}
        for _ in range(limits["sql_attempts"]):
            plan = await self.ask("sql_planner", request) or {}
            if language is None and isinstance(plan.get("language"), str):
                language = plan["language"]
            if plan.get("status") == "needs_clarification" and isinstance(plan.get("clarification"), str) \
                    and plan["clarification"].strip():
                return reply("needs_clarification", without_names(plan["clarification"].strip()[:300], dataset["views"]))
            if plan.get("status") == "unsupported":
                return reply()
            try:
                sql, params, conditions = check(plan.get("sql"), plan.get("params") or {}, dataset["views"],
                                                limits["max_rows"])
                await self.review(request, plan)
                rows = await self.execute_with_retry(sql, params, limits)
                break
            except UnsafeQuery as exc:
                error = str(exc)
            except (psycopg.errors.InsufficientPrivilege, psycopg.errors.UndefinedTable,
                    psycopg.errors.InvalidSchemaName, psycopg.errors.UndefinedObject) as exc:
                # The query passed the check, so the declared view or the role is missing on the server.
                logging.getLogger(__name__).error("Dataset %s is not set up: %s", name, type(exc).__name__)
                raise ApiError("SERVICE_NOT_READY") from exc
            except (psycopg.ProgrammingError, psycopg.DataError) as exc:
                error = (exc.diag.message_primary or type(exc).__name__)[:200]
            logging.getLogger(__name__).info("sql_planner rejected trace_id=%s", trace_id)
            request = {**request, "previous_sql": plan.get("sql"), "previous_error": error}
        else:
            return reply()
        truncated = len(rows) > limits["max_rows"]
        rows = rows[:limits["max_rows"]]
        if not any(value is not None for row in rows for value in row.values()):
            return reply()
        lines = ["; ".join(f"{key}: {plain(value)}" for key, value in row.items()) for row in rows]
        while sum(map(len, lines)) + len(lines) > limits["max_result_chars"]:
            lines.pop()
            truncated = True
        if not lines:
            return reply()
        result = "\n".join(lines)
        # The query itself tells the writer and the judge what each figure covers.
        evidence = (f"Dataset: {dataset['description']}. {dataset.get('notes', '')}\nData as of: {dataset['as_of']}\n"
                    f"Query: {sql}\nParameters: {json.dumps(params, ensure_ascii=False)}\n"
                    f"Truncated: {str(truncated).lower()}\nResult ({len(lines)} rows):\n{result}")
        answer = await self.write_answer(question, language, evidence, rows[:len(lines)], truncated)
        if not answer:
            return reply()
        return reply("answered", answer, [DataSource(
            dataset=name, description=dataset["description"], as_of=dataset["as_of"],
            queried_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), conditions=conditions,
            result_excerpt="\n".join(lines[:EXCERPT_ROWS]), row_count=len(lines),
            truncated=truncated or len(lines) > EXCERPT_ROWS)])

    async def write_answer(self, question: str, language: str | None, evidence: str, rows: list[dict],
                           truncated: bool) -> str | None:
        """Return an answer whose figures and statements match the result, or None."""
        request = {"question": question, "question_language": language or "vi", "truncated": truncated,
                   "evidence": evidence}
        for _ in range(load_config("verification.yaml")["max_regenerations"] + 1):
            written = await self.ask("sql_answer", request) or {}
            answer = written.get("answer")
            if written.get("status") != "answered" or not isinstance(answer, str) or not answer.strip():
                return None
            answer = real_line_breaks(answer)
            unsupported = unknown_numbers(answer, f"{question}\n{evidence}", rows) \
                or await self.verifier.unsupported(question, answer, [evidence])
            if not unsupported:
                return answer
            request = {**request, "previous_answer": answer, "unsupported_claims": unsupported}
        return None
