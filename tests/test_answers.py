from docintel.answering import answer, ExtractiveTestProvider
from docintel.contracts import Ask, Draft, Evidence, ProposedClaim

ROW = Evidence(id="row", version_id="trial", page=4, filename="trial.pdf", section="Results",
               text="Group: Group B | Visit: Week 8 | Median latency (ms): 120")
ASK = Ask(question="What was Group B's median latency at week 8?", version_ids=["trial"])


def test_specific_measurement():
    result = answer(ASK, [ROW], ExtractiveTestProvider())
    assert result.claims[0].text == "Median latency was 120 ms (Group: Group B, Visit: Week 8)."
    assert result.claims[0].citations == [ROW]
    assert result.status == "answered"
    for question in ["What was Group A's median latency at week 8?", "What was Group B's latency at week 12?"]:
        assert answer(ASK.model_copy(update={"question": question}), [ROW], ExtractiveTestProvider()).status == "insufficient_evidence"


def test_unknown_id_and_wrong_unit_cannot_be_published():
    class Faulty(ExtractiveTestProvider):
        def propose(self, question, evidence):
            return Draft(claims=[ProposedClaim(text=ROW.text, evidence_ids=["row"]),
                                 ProposedClaim(text="120 seconds", evidence_ids=["row"]),
                                 ProposedClaim(text=ROW.text, evidence_ids=["other"])])

    result = answer(ASK, [ROW], Faulty())
    assert result.status == "partial" and len(result.claims) == 1


def test_wrong_group_altered_excerpt_and_out_of_scope_source_are_rejected():
    other = ROW.model_copy(update={"id": "foreign", "version_id": "other"})
    class Faulty(ExtractiveTestProvider):
        def propose(self, question, evidence):
            return Draft(claims=[
                ProposedClaim(text=ROW.text.replace("Group B", "Group A"), evidence_ids=["row"]),
                ProposedClaim(text=ROW.text.replace("120", "125"), evidence_ids=["row"]),
                ProposedClaim(text=other.text, evidence_ids=["foreign"]),
            ])
    result = answer(ASK, [ROW, other], Faulty())
    assert result.status == "insufficient_evidence" and result.claims == []
