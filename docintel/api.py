from pathlib import Path
import os

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from docintel.config import Settings
from docintel.contracts import Ask, Evidence, JobReceipt, JobStatus, LibraryDocument, QuestionResult, UploadReceipt
from docintel.db import cleanup_files, connect, enqueue, new_id
from docintel.storage import InvalidPDF, stage_pdf


def required(row):
    if row is None:
        raise HTTPException(404, "This item is no longer available.")
    return row


LIBRARY = """SELECT d.id, d.filename, v.id AS version_id, v.pages, v.warnings,
    j.id AS job_id, CASE WHEN j.status='done' THEN 'ready' ELSE j.status END AS status, j.error
    FROM documents d JOIN versions v ON v.document_id=d.id
    JOIN job_versions link ON link.version_id=v.id JOIN jobs j ON j.id=link.job_id AND j.kind='ingest'"""


def create_app(settings=None):
    app = FastAPI(title="DocIntel")
    cfg = settings or Settings.load()

    @app.get("/api/health")
    def health():
        with connect(cfg) as db:
            db.execute("SELECT id FROM versions LIMIT 0")
        return {"status": "ok", "provider": cfg.generation}

    @app.post("/api/documents", status_code=202, response_model=UploadReceipt)
    def upload(file: UploadFile):
        name = Path((file.filename or "document.pdf").replace("\\", "/")).name[:255]
        try:
            with stage_pdf(file.file, cfg.files, cfg.upload_limit) as (temp, digest, pages):
                with connect(cfg) as db:
                    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (digest,))
                    existing = db.execute(LIBRARY + " WHERE d.digest=%s", (digest,)).fetchone()
                    if existing:
                        return existing
                    did, vid = new_id(), new_id()
                    db.execute("INSERT INTO documents(id,digest,filename) VALUES (%s,%s,%s)", (did, digest, name))
                    db.execute("INSERT INTO versions(id,document_id,pages,parser) VALUES (%s,%s,%s,%s)",
                               (vid, did, pages, cfg.parser))
                    job = enqueue(db, "ingest", {"version_id": vid}, [vid])
                    destination = cfg.files / (did + ".pdf")
                    temp.replace(destination)
                    try:
                        db.commit()
                    except Exception:
                        destination.unlink(missing_ok=True)
                        raise
                    return {"id": did, "version_id": vid, "job_id": job, "status": "queued"}
        except InvalidPDF as error:
            raise HTTPException(413 if "limit" in str(error) else 422, str(error)) from error

    @app.get("/api/documents", response_model=list[LibraryDocument])
    def documents():
        with connect(cfg) as db:
            return db.execute(LIBRARY + " ORDER BY d.created_at, d.id").fetchall()

    @app.get("/api/versions/{vid}/file")
    def original(vid: str):
        with connect(cfg) as db:
            row = required(db.execute("SELECT document_id FROM versions WHERE id=%s", (vid,)).fetchone())
        return FileResponse(cfg.files / (row["document_id"] + ".pdf"), media_type="application/pdf")

    @app.get("/api/evidence/{eid}", response_model=Evidence)
    def evidence(eid: str):
        with connect(cfg) as db:
            return required(db.execute("""SELECT p.*, d.filename FROM passages p
                JOIN versions v ON v.id=p.version_id JOIN documents d ON d.id=v.document_id
                WHERE p.id=%s""", (eid,)).fetchone())

    @app.delete("/api/documents/{did}", status_code=204)
    def delete(did: str):
        with connect(cfg) as db:
            required(db.execute("SELECT id FROM documents WHERE id=%s FOR UPDATE", (did,)).fetchone())
            versions = db.execute("SELECT id FROM versions WHERE document_id=%s FOR UPDATE", (did,)).fetchall()
            db.execute("""DELETE FROM jobs WHERE id IN (
                SELECT job_id FROM job_versions WHERE version_id=ANY(%s))""", ([r["id"] for r in versions],))
            db.execute("INSERT INTO file_cleanup VALUES (%s)", (did,))
            db.execute("DELETE FROM documents WHERE id=%s", (did,))
        cleanup_files(cfg)

    @app.post("/api/analyses", status_code=202, response_model=JobReceipt)
    def ask(request: Ask):
        versions = sorted(set(request.version_ids))
        with connect(cfg) as db:
            rows = db.execute("SELECT indexed_with FROM versions WHERE id=ANY(%s) ORDER BY id FOR SHARE",
                              (versions,)).fetchall()
            if len(rows) != len(versions) or any(not r["indexed_with"] for r in rows):
                raise HTTPException(409, "Select indexed PDFs and try again.")
            return {"job_id": enqueue(db, "question", request.model_dump(), versions)}

    @app.get("/api/jobs/{jid}", response_model=JobStatus)
    def status(jid: str):
        with connect(cfg) as db:
            row = required(db.execute("SELECT id,kind,status,attempts,error FROM jobs WHERE id=%s", (jid,)).fetchone())
            return {**row, "result_id": jid if row["kind"] == "question" and row["status"] == "done" else None}

    @app.post("/api/jobs/{jid}/retry", status_code=202, response_model=JobReceipt)
    def retry(jid: str):
        with connect(cfg) as db:
            job = required(db.execute("SELECT status FROM jobs WHERE id=%s FOR UPDATE", (jid,)).fetchone())
            if job["status"] == "done":
                raise HTTPException(409, "Job already completed.")
            if job["status"] == "failed":
                db.execute("UPDATE jobs SET status='queued',token=NULL,error=NULL,attempts=0 WHERE id=%s", (jid,))
            return {"job_id": jid}

    @app.get("/api/analyses/{aid}", response_model=QuestionResult)
    def analysis(aid: str):
        with connect(cfg) as db:
            row = required(db.execute("SELECT status,result FROM jobs WHERE kind='question' AND id=%s", (aid,)).fetchone())
            if row["status"] != "done":
                raise HTTPException(409, "Answer is not ready.")
            return row["result"]

    build = Path(os.getenv("FRONTEND_DIST", "frontend/dist"))
    if build.is_dir():
        app.mount("/", StaticFiles(directory=build, html=True), name="workspace")
    return app

