"""In-process API client that acts as an Admin. For evaluation runs only."""
from fastapi.testclient import TestClient

from app.auth import Principal, current_user
from app.main import app


def admin_client() -> TestClient:
    app.dependency_overrides[current_user] = lambda: Principal("evaluation", "evaluation", "Admin")
    return TestClient(app)
