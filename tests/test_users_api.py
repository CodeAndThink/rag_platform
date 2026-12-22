import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import auth
from app.main import app

ROUTES = [("GET", "/v1/users", None), ("POST", "/v1/users", {"username": "x", "password": "y", "role": "Admin"}),
          ("PATCH", "/v1/users/u1", {"role": "Admin"}), ("POST", "/v1/users/u1/unlock", None),
          ("POST", "/v1/users/u1/reset-password", {"password": "x"})]


class UserApiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(app.dependency_overrides.clear)

    def act_as(self, role):
        app.dependency_overrides[auth.current_user] = lambda: auth.Principal("u1", "name", role, "trace")

    def test_user_role_is_refused(self):
        self.act_as("User")
        with patch.object(auth, "record_denied") as denied, patch.object(auth, "users") as users:
            for method, path, body in ROUTES:
                self.assertEqual(self.client.request(method, path, json=body).status_code, 403, path)
        self.assertEqual(denied.call_count, len(ROUTES))
        self.assertEqual(users.mock_calls, [])

    def test_unknown_account(self):
        self.act_as("Admin")
        with patch.object(auth.users, "update", return_value=None):
            response = self.client.patch("/v1/users/none", json={"active": False})
        self.assertEqual(response.json()["error"]["code"], "RESOURCE_NOT_FOUND")

    def test_update_rejects_empty_and_unknown_fields(self):
        self.act_as("Admin")
        for body in ({}, {"password_hash": "x"}, {"role": "Owner"}):
            self.assertEqual(self.client.patch("/v1/users/u1", json=body).status_code, 422)

    def test_weak_new_password_names_its_field(self):
        self.act_as("User")
        with patch("app.user_api.jwt_secret"):
            response = self.client.post("/v1/auth/change-password",
                                        json={"current_password": "x", "new_password": "short"})
        self.assertEqual(response.json()["error"]["fields"][0]["field"], "new_password")


if __name__ == "__main__":
    unittest.main()
