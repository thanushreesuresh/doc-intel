import pytest
from pydantic import ValidationError
from docintel.contracts import Answer, Ask, ProposedClaim


def test_empty_selection_and_uncited_claim_are_rejected():
    with pytest.raises(ValidationError):
        Ask(question="What changed?", version_ids=[])
    with pytest.raises(ValidationError):
        ProposedClaim(text="120 ms", evidence_ids=[])


def test_abstention_has_no_claims():
    assert Answer(status="insufficient_evidence", claims=[], gaps=["Week 12 unavailable"]).gaps
    with pytest.raises(ValidationError):
        Answer(status="answered", claims=[], gaps=[])


def test_public_schema_names_the_client_payloads():
    from pathlib import Path
    from docintel.api import create_app
    from docintel.config import Settings
    spec = create_app(Settings("", Path("."), 1024, "native", "test", "test")).openapi()
    for path, method, code, model in [
        ("/api/documents", "post", "202", "UploadReceipt"),
        ("/api/jobs/{jid}", "get", "200", "JobStatus"),
        ("/api/analyses/{aid}", "get", "200", "QuestionResult"),
    ]:
        schema = spec["paths"][path][method]["responses"][code]["content"]["application/json"]["schema"]
        assert schema["$ref"].endswith("/" + model)
