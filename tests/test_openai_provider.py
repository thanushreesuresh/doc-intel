import json

import httpx
import openai
import pytest

from docintel.answering import answer, ExtractiveTestProvider
from docintel.contracts import Ask, Evidence
from docintel.providers import OpenAIProvider, ProviderError, generation_provider


ASK = Ask(question="What was Group B's median latency at week 8?", version_ids=["trial"])
ROW = Evidence(id="one", filename="trial.pdf", version_id="trial", section="Table", page=4,
               text="Group: Group B | Visit: Week 8 | Median latency (ms): 120")


def structured(payload):
    return httpx.Response(200, json={
        "id": "resp_mock", "object": "response", "created_at": 0, "model": "mock",
        "status": "completed", "output": [{"id": "msg", "type": "message", "role": "assistant",
            "status": "completed", "content": [{"type": "output_text", "annotations": [],
                                                "text": json.dumps(payload)}]}],
    })


def adapter(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = openai.OpenAI(api_key="unit-test", http_client=http, max_retries=0)
    return OpenAIProvider(client, "mock")


@pytest.mark.parametrize("supported", [True, False])
def test_provider_grounding(supported):
    calls = []
    def handle(request):
        body = json.loads(request.content)
        data = json.loads(body["input"])
        assert body["store"] is False
        assert data["passages"] == [{"id":"one", "text":ROW.text}]
        calls.append(data)
        if "claim" in data:
            return structured({"supported": supported})
        return structured({"claims": [{"text": "Group B had a median latency of 120 ms at week 8.",
                                        "evidence_ids": ["one"]}], "gaps": []})

    result = answer(ASK, [ROW], adapter(handle))
    assert len(calls) == 2
    if supported:
        assert result.claims[0].citations == [ROW]
    else:
        assert result.status == "insufficient_evidence"


@pytest.mark.parametrize("failure,message", [
    ("timeout", "timed out"), ("rate", "rate limit"), ("quota", "quota"), ("invalid", "invalid"),
    ("auth", "denied"), ("incomplete", "completed structured"),
])
def test_failures_are_safe_job_errors(failure, message):
    def handle(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("private detail", request=request)
        if failure == "invalid":
            return structured({"claims": "private detail"})
        if failure == "incomplete":
            return httpx.Response(200, json={"id": "resp", "status": "incomplete", "output": []})
        code = "insufficient_quota" if failure == "quota" else failure
        return httpx.Response(401 if failure == "auth" else 429,
                              json={"error": {"message": "private detail", "code": code}})
    with pytest.raises(ProviderError, match=message) as error:
        adapter(handle).propose(ASK.question, [ROW])
    assert "private detail" not in str(error.value)


def test_test_provider_is_still_local():
    assert isinstance(generation_provider("test"), ExtractiveTestProvider)
