"""In-process API client that acts as an Admin. For evaluation runs only."""
from fastapi.testclient import TestClient

from app.auth import Principal, current_asker, current_user
from app.main import app


def admin_client() -> TestClient:
    for dependency in (current_user, current_asker):
        app.dependency_overrides[dependency] = lambda: Principal("evaluation", "evaluation", "Admin")
    return TestClient(app)
