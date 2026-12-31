from fastapi.testclient import TestClient

from docintel.api import create_app
from docintel.db import connect, take_job
from docintel.worker import owns, run_one
from conftest import PAPERS


def test_library_and_scoped_answer(workspace):
    api = TestClient(create_app(workspace))
    assert api.get("/api/health").status_code == 200
    pdf = (PAPERS / "trial.pdf").read_bytes()
    def upload():
        response = api.post("/api/documents", files={"file": ("trial.pdf", pdf)})
        assert response.status_code == 202, response.text
        return response.json()
    first = upload()
    assert upload()["job_id"] == first["job_id"]
    assert api.get(f"/api/versions/{first['version_id']}/file").content == pdf
    assert run_one(workspace)
    assert api.get("/api/documents").json()[0]["status"] == "ready"
    request = {"version_ids": [first["version_id"]], "question": "What was Group B's median latency at week 8?"}
    job = api.post("/api/analyses", json=request).json()["job_id"]
    assert run_one(workspace)
    result = api.get(f"/api/analyses/{job}").json()
    citation = result["claims"][0]["citations"][0]
    assert citation["page"] == 4
    assert api.get("/api/evidence/" + citation["id"]).json() == citation
    assert api.delete("/api/documents/" + first["id"]).status_code == 204
    assert api.get(f"/api/analyses/{job}").status_code == 404
    assert not list(workspace.files.iterdir())


def test_expired_worker_cannot_publish(workspace):
    api = TestClient(create_app(workspace))
    doc = api.post("/api/documents", files={"file": ("trial.pdf", (PAPERS / "trial.pdf").read_bytes())}).json()
    with connect(workspace) as db:
        first = take_job(db)
        assert take_job(db) is None
        db.execute("UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=%s", (first["id"],))
        second = take_job(db)
        assert second["token"] != first["token"] and not owns(db, first)
    api.delete("/api/documents/" + doc["id"])
    with connect(workspace) as db:
        assert not owns(db, second)

