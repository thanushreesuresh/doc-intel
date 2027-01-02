"""The test provider retrieves verbatim passages. It has no network client."""
import re

from docintel.contracts import Answer, Claim, Draft, ProposedClaim

GAP = "The selected sources do not provide enough evidence to answer this question."
STOP = set("a an are at by did do does for from in is it of on paper report reported the this to was were what which s".split())


def words(text):
    lower = text.lower()
    conditions = set(re.findall(r"\b(?:group|week|day|arm|visit)\s+[a-z0-9]+\b", lower))
    return (set(re.findall(r"[a-z0-9]+", lower)) - STOP) | conditions


def extractive_answer(text):
    """Read a single measured value from a labeled row, retaining every qualifier."""
    fields = [cell.partition(": ") for cell in text.split(" | ")]
    if len(fields) < 2 or any(not sep or not label or not value for label, sep, value in fields):
        return text
    measurements = []
    qualifiers = []
    for label, _, value in fields:
        metric = re.fullmatch(r"(.+) \(([^()]+)\)", label)
        if metric and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value):
            measurements.append(f"{metric[1]} was {value} {metric[2]}")
        else:
            qualifiers.append(f"{label}: {value}")
    if len(measurements) != 1 or not qualifiers:
        return text
    return f"{measurements[0]} ({', '.join(qualifiers)})."


class ExtractiveTestProvider:
    def supports(self, question, claim, evidence):
        needed = words(question)
        return bool(needed) and any(claim in (e.text, extractive_answer(e.text)) and needed <= words(e.text) for e in evidence)

    def propose(self, question, evidence):
        # Deliberately conservative. Preserve the actual row, value, unit, and conditions.
        for passage in evidence:
            text = extractive_answer(passage.text)
            if len(text) <= 2000 and self.supports(question, text, [passage]):
                return Draft(claims=[ProposedClaim(text=text, evidence_ids=[passage.id])])
        return Draft(gaps=[GAP])


def answer(ask, evidence, provider):
    available = {e.id: e for e in evidence if e.version_id in ask.version_ids}
    draft = provider.propose(ask.question, list(available.values()))
    claims = []
    gaps = list(draft.gaps)
    for proposal in draft.claims:
        refs = [available[key] for key in dict.fromkeys(proposal.evidence_ids) if key in available]
        all_present = set(proposal.evidence_ids) == {ref.id for ref in refs}
        if all_present and provider.supports(ask.question, proposal.text, refs):
            claims.append(Claim(text=proposal.text, citations=refs))
        else:
            gaps.append("A proposed claim could not be verified against the selected passages.")
    if not claims and not gaps:
        gaps.append(GAP)
    status = ("partial" if gaps else "answered") if claims else "insufficient_evidence"
    return Answer(status=status, claims=claims, gaps=gaps)
