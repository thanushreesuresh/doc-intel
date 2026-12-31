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

