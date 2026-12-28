import time
import unittest
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient

from app import auth
from app.errors import ApiError
from app.main import app

SECRET = "unit-test-secret-" + "x" * 32
USER = {"id": "u1", "username": "reader", "role": "User", "active": True, "token_version": 1, "locked_at": None,
        "password_hash": auth.hasher.hash("correct horse battery")}


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        for item in (patch.object(auth, "jwt_secret", return_value=SECRET),
                     patch.object(auth.users, "by_id", side_effect=lambda value: self.row if value == "u1" else None),
                     patch.object(auth.users, "begin_login",
                                  side_effect=lambda value: self.row if value == "reader" else None)):
            item.start()
            self.addCleanup(item.stop)
        for name in ("complete_login", "record_lock"):
            item = patch.object(auth.users, name)
            setattr(self, name, item.start())
            self.addCleanup(item.stop)
        self.row = dict(USER)

    def status(self, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        with patch("app.document_api.documents.list", return_value=[]):
            return self.client.get("/v1/documents", headers=headers).status_code

    def test_login_then_access(self):
        response = self.client.post("/v1/auth/login", json={"username": "reader", "password": "correct horse battery"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["role"], "User")
        self.assertEqual(self.status(response.json()["access_token"]), 200)

    def test_login_failures_look_the_same(self):
        wrong = self.client.post("/v1/auth/login", json={"username": "reader", "password": "wrong"})
        unknown = self.client.post("/v1/auth/login", json={"username": "nobody", "password": "wrong"})
        self.row["active"] = False
        disabled = self.client.post("/v1/auth/login",
                                    json={"username": "reader", "password": "correct horse battery"})
        for response in (wrong, unknown, disabled):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "INVALID_CREDENTIALS")

    def test_only_a_correct_password_clears_the_count(self):
        self.client.post("/v1/auth/login", json={"username": "reader", "password": "wrong"})
        self.complete_login.assert_not_called()
        self.record_lock.assert_not_called()
        self.client.post("/v1/auth/login", json={"username": "reader", "password": "correct horse battery"})
        self.complete_login.assert_called_once_with("u1")

    def test_attempt_that_locks_is_recorded(self):
        self.row["locked_at"] = "now"
        response = self.client.post("/v1/auth/login", json={"username": "reader", "password": "wrong"})
        self.assertEqual(response.status_code, 401)
        self.record_lock.assert_called_once()

    def test_missing_or_bad_tokens(self):
        now = int(time.time())
        claims = {"sub": "u1", "ver": 1, "iat": now, "exp": now + 60}
        self.assertEqual(self.status(jwt.encode(claims, SECRET, "HS256")), 200)
        self.assertEqual(self.status(), 401)
        for token in ("garbage",
                      jwt.encode({**claims, "exp": now - 1}, SECRET, "HS256"),
                      jwt.encode(claims, "another-secret-" + "y" * 32, "HS256"),
                      jwt.encode({**claims, "sub": "missing"}, SECRET, "HS256"),
                      jwt.encode({"sub": "u1", "ver": 1}, SECRET, "HS256"),
                      jwt.encode(claims, None, "none")):
            self.assertEqual(self.status(token), 401)

    def test_disable_and_password_change_revoke_token(self):
        token, _ = auth.issue_token(self.row)
        self.row["token_version"] = 2
        self.assertEqual(self.status(token), 401)
        self.row.update(token_version=1, active=False)
        self.assertEqual(self.status(token), 401)

    def test_role_claim_in_token_is_ignored(self):
        now = int(time.time())
        token = jwt.encode({"sub": "u1", "ver": 1, "role": "Admin", "iat": now, "exp": now + 60}, SECRET, "HS256")
        with patch.object(auth, "record_denied") as denied:
            response = self.client.post("/v1/documents/any/delete-requests",
                                        headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 403)
        denied.assert_called_once()

    @patch.dict("os.environ", {"GUEST_QUESTIONS": "false"})
    def test_every_v1_route_requires_token(self):
        checked = 0
        for path, operations in app.openapi()["paths"].items():
            if not path.startswith("/v1/") or path == "/v1/auth/login":
                continue
            for method in operations:
                response = self.client.request(method, path.replace("{", "").replace("}", ""))
                self.assertEqual(response.status_code, 401, f"{method} {path}")
                checked += 1
        self.assertGreaterEqual(checked, 13)

    def test_health_is_open(self):
        self.assertEqual(self.client.get("/health/live").status_code, 200)

    def test_password_policy(self):
        with self.assertRaises(ValueError):
            auth.hash_password("short")


class SecretTests(unittest.TestCase):
    def test_short_secret_is_rejected(self):
        for value in ("", "short"):
            with patch.object(auth, "Settings") as settings:
                settings.return_value.jwt_secret = value
                with self.assertRaises(ApiError):
                    auth.jwt_secret()

    def test_missing_secret_returns_503(self):
        with patch.object(auth, "jwt_secret", side_effect=ApiError("AUTH_NOT_CONFIGURED")):
            response = TestClient(app).get("/v1/documents", headers={"Authorization": "Bearer x"})
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
