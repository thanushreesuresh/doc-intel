from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from fastapi.testclient import TestClient

from docintel.api import create_app
from docintel.db import connect, enqueue
from docintel.retrieval import TestEmbeddings as SmallVectors
from docintel import worker
from conftest import PAPERS


def test_concurrent_upload_and_retry(workspace):
    client = TestClient(create_app(workspace))
    data = (PAPERS / "trial.pdf").read_bytes()

    def upload():
        response = client.post("/api/documents", files={"file": ("trial.pdf", data)})
        assert response.status_code == 202
        return response.json()["job_id"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(lambda _: upload(), range(2)))
    assert a == b
    doc, = client.get("/api/documents").json()
    request = {"version_ids": [doc["version_id"]], "question": "What was median latency at week 8?"}
    assert client.post("/api/analyses", json=request).status_code == 409
    worker.run_one(replace(workspace, embedding="unavailable"))
    assert client.get("/api/jobs/" + a).json()["status"] == "failed"
    for _ in range(2):
        assert client.post("/api/jobs/" + a + "/retry").status_code == 202
    assert worker.run_one(workspace)
    assert client.get("/api/documents").json()[0]["status"] == "ready"
    assert client.post("/api/jobs/" + a + "/retry").status_code == 409
    assert not worker.run_one(workspace)


def test_atomic_reindex_preserves_evidence_and_question_failure_is_distinct(workspace, monkeypatch):
    client = TestClient(create_app(workspace))
    doc = client.post("/api/documents", files={"file": ("trial.pdf", (PAPERS / "trial.pdf").read_bytes())}).json()
    worker.run_one(workspace)
    vid = doc["version_id"]
    with connect(workspace) as db:
        before = db.execute("SELECT id FROM passages WHERE version_id=%s ORDER BY id", (vid,)).fetchall()
        reindex = enqueue(db, "reindex", {"version_id": vid}, [vid])
    class Broken(SmallVectors):
        revision = "broken"
        def embed_documents(self, texts):
            raise RuntimeError("injected")
    monkeypatch.setattr(worker, "embedding_provider", lambda _: Broken())
    worker.run_one(workspace)
    assert client.get("/api/jobs/" + reindex).json()["status"] == "failed"
    with connect(workspace) as db:
        assert db.execute("SELECT indexed_with FROM versions WHERE id=%s", (vid,)).fetchone()["indexed_with"] == SmallVectors.revision

    class Larger(SmallVectors):
        revision = "test-129"
        def embed_query(self, text):
            return [*super().embed_query(text), 1.0]
    monkeypatch.setattr(worker, "embedding_provider", lambda _: Larger())
    client.post("/api/jobs/" + reindex + "/retry")
    worker.run_one(workspace)
    with connect(workspace) as db:
        after = db.execute("SELECT id FROM passages WHERE version_id=%s ORDER BY id", (vid,)).fetchall()
        assert after == before
        assert db.execute("SELECT DISTINCT vector_dims(embedding) AS n FROM chunks").fetchall() == [{"n": 129}]

    job = client.post("/api/analyses", json={"question":"Week 8 latency?", "version_ids":[vid]}).json()["job_id"]
    worker.run_one(replace(workspace, generation="unavailable"))
    assert client.get("/api/jobs/" + job).json()["status"] == "failed"
    assert client.get("/api/analyses/" + job).status_code == 409


def _parse_until_killed(settings, entered):
    from threading import Event
    from unittest.mock import patch
    from docintel.parsing import read_native

    def paused(path):
        for passage in read_native(path):
            yield passage
            entered.set()
            Event().wait()

    with patch("docintel.parsing.read_native", paused):
        worker.run_one(settings)


def test_process_death_mid_parse_keeps_one_copy_and_coverage(workspace, mixed_scan):
    import multiprocessing
    from collections import Counter
    from docintel.parsing import parse

    api = TestClient(create_app(workspace))
    doc = api.post("/api/documents", files={"file": ("mixed.pdf", mixed_scan.read_bytes())}).json()
    ctx = multiprocessing.get_context("spawn")
    entered = ctx.Event()
    child = ctx.Process(target=_parse_until_killed, args=(workspace, entered))
    child.start()
    try:
        assert entered.wait(timeout=30)
        assert api.get("/api/jobs/" + doc["job_id"]).json()["status"] == "running"
    finally:
        child.kill()
        child.join(timeout=10)
    assert child.exitcode is not None and child.exitcode != 0
    with connect(workspace) as db:
        assert db.execute("SELECT id FROM passages").fetchall() == []
        assert db.execute("SELECT id FROM chunks").fetchall() == []
        db.execute("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (doc["job_id"],))
    assert worker.run_one(workspace)
    assert api.get("/api/jobs/" + doc["job_id"]).json()["attempts"] == 2
    expected, warnings = parse(mixed_scan, "native", 5)
    paper, = api.get("/api/documents").json()
    assert paper["status"] == "ready" and paper["warnings"] == warnings
    assert "PDF page 5 has no readable evidence." in warnings
    with connect(workspace) as db:
        rows = db.execute("SELECT page, text, method FROM passages WHERE version_id=%s", (doc["version_id"],)).fetchall()
        assert Counter((r["page"], r["text"], r["method"]) for r in rows) == Counter(
            (p.page, p.text, p.method) for p in expected)
        # Each passage in this short fixture fits in a single chunk.
        assert db.execute("SELECT count(*) AS n FROM chunks").fetchone()["n"] == len(expected)
    assert not worker.run_one(workspace)


def test_deleting_a_leased_document_preserves_other_answers(workspace):
    from docintel.db import take_job

    api = TestClient(create_app(workspace))
    other = api.post("/api/documents", files={"file": ("comparison.pdf", (PAPERS / "comparison.pdf").read_bytes())}).json()
    assert worker.run_one(workspace)
    ask = {"question": "What was median latency at week 8?", "version_ids": [other["version_id"]]}
    answer_id = api.post("/api/analyses", json=ask).json()["job_id"]
    assert worker.run_one(workspace)
    before = api.get("/api/analyses/" + answer_id).json()
    assert before["status"] == "answered"
    trial = api.post("/api/documents", files={"file": ("trial.pdf", (PAPERS / "trial.pdf").read_bytes())}).json()
    with connect(workspace) as db:
        lease = take_job(db)
        assert lease["id"] == trial["job_id"]
    assert api.delete("/api/documents/" + trial["id"]).status_code == 204
    worker.index_document(workspace, lease, SmallVectors())
    assert api.get("/api/jobs/" + trial["job_id"]).status_code == 404
    assert api.get("/api/analyses/" + answer_id).json() == before
    assert {f.name for f in workspace.files.iterdir()} == {other["id"] + ".pdf"}
    with connect(workspace) as db:
        assert db.execute("SELECT DISTINCT version_id FROM passages").fetchall() == [{"version_id": other["version_id"]}]
