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


def test_failed_job_and_answer_examples_validate():
    from docintel.contracts import JobStatus, QuestionResult

    failed = JobStatus(id="job", kind="question", status="failed", attempts=1,
                       error="The provider is unavailable.", result_id=None)
    assert failed.model_dump()["result_id"] is None
    citation = dict(id="row", version_id="trial", filename="trial.pdf", page=4,
                    section="Results", text="Group: Group B | Visit: Week 8 | Median latency (ms): 120")
    claim = {"text": "Group B recorded 120 ms at week 8.", "citations": [citation]}
    for status, claims, gaps in [
        ("answered", [claim], []),
        ("partial", [claim], ["Week 12 was not reported."]),
        ("insufficient_evidence", [], ["Week 12 was not reported."]),
    ]:
        result = QuestionResult(status=status, claims=claims, gaps=gaps, question="What was recorded?",
                                version_ids=["trial"], coverage=[], provider="test")
        assert QuestionResult.model_validate_json(result.model_dump_json()) == result
