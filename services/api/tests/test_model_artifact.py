import json
from pathlib import Path

import pytest

from src.triage import ROOT
from src.triage.model import METADATA_PATH, ArtifactError, TriageModel

BASELINE = json.loads((ROOT / "docs" / "phase1" / "baseline_metrics.json").read_text())["models"]["calibrated_linear_svc"]
MANIFEST = json.loads((ROOT / "ml" / "data" / "snapshots" / "v1" / "manifest.json").read_text())
META = json.loads(METADATA_PATH.read_text())


@pytest.fixture(scope="module")
def model():
    return TriageModel()


def test_metadata_matches_phase1_selection_and_results():
    assert META["model"]["C"] == BASELINE["C"]
    assert META["abstention"]["threshold"] == BASELINE["abstention"]["val"]["threshold"] == 0.6
    assert META["abstention"]["val"] == BASELINE["abstention"]["val"]
    assert META["test"]["macro_f1"] == BASELINE["test"]["macro_f1"]
    assert META["test"]["per_class_f1"]["Question/Support"] == 0.0
    assert META["model"]["features"] == json.loads((ROOT / "docs" / "phase1" / "baseline_metrics.json").read_text())["data"]["features"]
    assert META["training_data"]["dataset_sha256"] == MANIFEST["dataset_file"]["sha256"]


def test_artifact_loads_with_verified_hash(model):
    assert model.version == META["version"] == "triage-v1"
    assert model.classes == ["Bug", "Documentation", "Feature Request", "Question/Support"]
    assert model.threshold == 0.6
    assert model.coef.shape == (4, META["model"]["features"])
    assert model.training_repos == ["frappe/erpnext", "frappe/frappe", "frappe/helpdesk", "scikit-learn/scikit-learn"]


def test_tampered_hash_is_refused(tmp_path: Path):
    bad = META | {"artifact": META["artifact"] | {"sha256": "0" * 64}}
    p = tmp_path / "meta.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ArtifactError, match="sha256"):
        TriageModel(p)


def test_missing_metadata_or_artifact_is_refused(tmp_path: Path):
    with pytest.raises(ArtifactError):
        TriageModel(tmp_path / "absent.json")
    p = tmp_path / "meta.json"
    p.write_text(json.dumps(META | {"artifact": META["artifact"] | {"path": "artifacts/absent.joblib"}}))
    with pytest.raises(ArtifactError, match="not found"):
        TriageModel(p)


def test_prediction_is_deterministic_and_probabilistic(model):
    a = model.predict("Stock ledger shows wrong valuation", "Expected 10, got 12", "frappe/erpnext")
    b = model.predict("Stock ledger shows wrong valuation", "Expected 10, got 12", "frappe/erpnext")
    assert a == b
    assert sum(a.probabilities.values()) == pytest.approx(1, abs=1e-3)
    assert a.candidate_category in model.classes


def test_template_text_is_cleaned_before_prediction(model):
    body = "### Information about bug\n\nThe report crashes\n\n### Module\n\naccounts\n\n### Version\n\n_No response_"
    text = model.clean("[Bug] report crashes", body, "frappe/erpnext")["text_clean"]
    assert "[Bug]" not in text and "###" not in text and "No response" not in text
    assert "report crashes" in text
    assert "accounts" not in text.split("\n")  # erpnext module boilerplate line


def test_prediction_confidence_is_unrounded_probability():
    m = TriageModel()
    pred = m.predict("Sales invoice total is wrong", "The grand total ignores the discount", "frappe/erpnext")
    x = m.vectorizer.transform([pred.text_clean])
    assert pred.confidence == float(m.model.predict_proba(x)[0].max())
