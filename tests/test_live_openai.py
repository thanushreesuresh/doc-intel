"""Opt-in live check. Only the synthetic trial fixture is indexed in this database."""
from dataclasses import replace
from io import BytesIO
import os
import re

from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest

from conftest import PAPERS
from docintel.api import create_app
from docintel.worker import run_one


@pytest.mark.skipif(os.getenv("DOCINTEL_LIVE_OPENAI") != "1", reason="explicit live opt-in required")
def test_live_trial_latency_and_page(workspace):
    settings = replace(workspace, generation="openai")
    client = TestClient(create_app(settings))
    original = (PAPERS / "trial.pdf").read_bytes()
    uploaded = client.post("/api/documents", files={"file": ("trial.pdf", original)})
    assert uploaded.status_code == 202
    version = uploaded.json()["version_id"]
    assert run_one(settings)
    submitted = client.post("/api/analyses", json={
        "question": "What was Group B's median latency at week 8?", "version_ids": [version],
    })
    assert submitted.status_code == 202
    job = submitted.json()["job_id"]
    assert run_one(settings)
    status = client.get("/api/jobs/" + job).json()
    assert status["status"] == "done", status.get("error")
    result = client.get("/api/analyses/" + job).json()
    assert result["provider"] == "openai" and result["status"] == "answered"
    matched = [(claim["text"], c) for claim in result["claims"]
               if re.search(r"\b120\s*(?:ms|milliseconds?)\b", claim["text"], re.I)
               for c in claim["citations"] if c["version_id"] == version and c["filename"] == "trial.pdf"
               and c["page"] == 4 and all(t in c["text"] for t in ("Group B", "Week 8", "Median latency (ms): 120"))]
    assert matched, "Expected a 120 ms claim citing the Group B, week 8 table row on PDF page 4."
    text, citation = matched[0]
    assert client.get("/api/evidence/" + citation["id"]).json() == citation
    pdf = client.get(f"/api/versions/{version}/file").content
    assert pdf == original
    page = PdfReader(BytesIO(pdf)).pages[citation["page"] - 1].extract_text()
    assert all(token in page for token in ("Group B", "Week 8", "120"))
    print(f"OpenAI: {text}\nVerified: trial.pdf, PDF p. 4 — {citation['text']}")
