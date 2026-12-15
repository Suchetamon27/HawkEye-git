import pytest
from fastapi.testclient import TestClient

from src import main


@pytest.fixture
def client():
    main.app.dependency_overrides[main.get_duplicate_index] = lambda: None
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()
