from fastapi.testclient import TestClient

from src.main import app


def test_health_returns_service_status() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "hawkeye-git-api",
        "version": "0.1.0",
    }
