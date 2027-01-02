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


def test_short_page_supplies_unmatched_continuation_only_from_selected_paper(workspace):
    from docintel.contracts import Ask
    from docintel.retrieval import TestEmbeddings, retrieve

    model = TestEmbeddings()
    with connect(workspace) as db:
        for version in ("selected", "other"):
            db.execute("INSERT INTO documents(id,digest,filename) VALUES (%s,%s,%s)", (version, version, version + ".pdf"))
            db.execute("INSERT INTO versions(id,document_id,pages,parser,indexed_with) VALUES (%s,%s,2,'native',%s)",
                       (version, version, model.revision))
            lines = ["Widget specifications"] * 9 + ["A widget is made of", "two metal parts."]
            for i, text in enumerate(lines):
                pid = f"{version}-{i}"
                db.execute("INSERT INTO passages VALUES (%s,%s,1,'',%s,'text',NULL)", (pid, version, text))
                db.execute("INSERT INTO chunks(passage_id,text,embedding) VALUES (%s,%s,%s::vector)",
                           (pid, text, str(model.embed_query(text))))
        ask = Ask(question="widget", version_ids=["selected"])
        assert "selected-10" not in {p.id for p in retrieve(db, ask, model)}
        hits = retrieve(db, ask, model, include_page_context=True)
        assert {"selected-9", "selected-10"} <= {p.id for p in hits}
        assert all(p.version_id == "selected" and p.page == 1 for p in hits)


def test_claim_links_backfill_and_reject_orphan_publication(workspace):
    import pytest
    from alembic import command
    from alembic.config import Config
    from psycopg.errors import ForeignKeyViolation
    from psycopg.types.json import Jsonb

    config = Config("alembic.ini")
    command.downgrade(config, "002_evidence_regions")
    api = TestClient(create_app(workspace))
    doc = api.post("/api/documents", files={"file": ("trial.pdf", (PAPERS / "trial.pdf").read_bytes())}).json()
    assert run_one(workspace)
    ask = {"version_ids": [doc["version_id"]], "question": "What was Group B's median latency at week 8?"}
    job = api.post("/api/analyses", json=ask).json()["job_id"]
    assert run_one(workspace)
    result = api.get("/api/analyses/" + job).json()
    citation = result["claims"][0]["citations"][0]
    command.upgrade(config, "head")
    with connect(workspace) as db:
        assert db.execute("SELECT * FROM claim_evidence").fetchall() == [
            {"job_id": job, "claim_number": 1, "passage_id": citation["id"]}
        ]
        citation["id"] = "missing-passage"
        with pytest.raises(ForeignKeyViolation), db.transaction():
            db.execute("UPDATE jobs SET result=%s WHERE id=%s", (Jsonb(result), job))
    assert api.get("/api/analyses/" + job).json() != result
    assert api.get("/api/evidence/missing-passage").status_code == 404
    assert api.delete("/api/documents/" + doc["id"]).status_code == 204
    with connect(workspace) as db:
        assert db.execute("SELECT * FROM claim_evidence").fetchall() == []
