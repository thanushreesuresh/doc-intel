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
