import threading
import time

from src import main
from src.triage import duplicates


def test_concurrent_cold_start_loads_model_once(monkeypatch):
    calls = []

    class SlowModel:
        def __init__(self):
            calls.append(1)
            time.sleep(0.05)

    monkeypatch.setattr(main, "TriageModel", SlowModel)
    main._load_model.cache_clear()
    try:
        results = []
        threads = [threading.Thread(target=lambda: results.append(main.get_model())) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(calls) == 1
        assert len({id(r) for r in results}) == 1
    finally:
        main._load_model.cache_clear()


def test_missing_duplicate_index_is_retried(monkeypatch):
    sentinel = object()
    available = []
    monkeypatch.setattr(duplicates.DuplicateIndex, "load", classmethod(lambda cls: sentinel if available else None))
    main._load_duplicate_index.cache_clear()
    try:
        assert main.get_duplicate_index() is None
        available.append(True)
        assert main.get_duplicate_index() is sentinel
    finally:
        main._load_duplicate_index.cache_clear()
