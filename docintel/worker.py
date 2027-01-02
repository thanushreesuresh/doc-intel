"""Lease a job, do expensive work outside transactions, and fence every publication."""
from contextlib import contextmanager
import logging
from threading import Event, Thread
import time

from psycopg.types.json import Jsonb

from docintel.answering import answer
from docintel.config import Settings
from docintel.contracts import Ask
from docintel.db import cleanup_files, connect, new_id, take_job
from docintel.parsing import parse
from docintel.providers import ProviderError, generation_provider
from docintel.retrieval import embedding_provider, IndexUnavailable, passage_chunks, retrieve


@contextmanager
def renew(settings, job):
    stop = Event()

    def pulse():
        while not stop.wait(25):
            with connect(settings) as db:
                if not db.execute("""UPDATE jobs SET lease_until=now()+interval '2 minutes'
                                      WHERE id=%s AND token=%s AND status='running'""",
                                  (job["id"], job["token"])).rowcount:
                    break

    thread = Thread(target=pulse, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def owns(db, job):
    return db.execute("""SELECT id FROM jobs WHERE id=%s AND token=%s AND status='running'
                         AND lease_until > now() FOR UPDATE""", (job["id"], job["token"])).fetchone()


def complete(db, job, result):
    db.execute("UPDATE jobs SET status='done', result=%s, lease_until=NULL WHERE id=%s",
               (Jsonb(result), job["id"]))


def index_document(settings, job, model):
    vid = job["payload"]["version_id"]
    with connect(settings) as db:
        source = db.execute("SELECT * FROM versions WHERE id=%s", (vid,)).fetchone()
        if not source:
            return
        if job["kind"] == "reindex":
            records = db.execute("SELECT * FROM passages WHERE version_id=%s ORDER BY id", (vid,)).fetchall()
            warnings = source["warnings"]
        else:
            records = None
    if records is None:
        items, warnings = parse(settings.files / (source["document_id"] + ".pdf"), source["parser"], source["pages"])
        records = [dict(id=new_id(), page=i.page, text=i.text, section=i.section, method=i.method, region=i.region) for i in items]
    chunks = [chunk for record in records for chunk in passage_chunks(record, model)]
    with connect(settings) as db:
        # Stage batches privately. No partial index becomes available to readers.
        db.execute("CREATE TEMP TABLE pending_chunks(passage_id text, text text, embedding vector) ON COMMIT DROP")
        with db.cursor() as cursor:
            for start in range(0, len(chunks), 64):
                batch = chunks[start:start+64]
                vectors = model.embed_documents([text for _, text in batch])
                cursor.executemany("INSERT INTO pending_chunks VALUES (%s,%s,%s::vector)",
                                   [(pid, text, str(vec)) for (pid, text), vec in zip(batch, vectors, strict=True)])
            if not owns(db, job):
                return
            if job["kind"] == "reindex":
                db.execute("DELETE FROM chunks USING passages p WHERE chunks.passage_id=p.id AND p.version_id=%s", (vid,))
            else:
                cursor.executemany("INSERT INTO passages(id,version_id,page,section,text,method,region) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                   [(r["id"], vid, r["page"], r["section"], r["text"], r["method"],
                                     list(r["region"]) if r["region"] else None) for r in records])
            db.execute("INSERT INTO chunks(passage_id,text,embedding) SELECT * FROM pending_chunks")
            db.execute("UPDATE versions SET indexed_with=%s, warnings=%s WHERE id=%s",
                       (model.revision, Jsonb(warnings), vid))
            complete(db, job, {"version_id": vid})


def run_one(settings):
    cleanup_files(settings)
    with connect(settings) as db:
        job = take_job(db)
    if job is None:
        return False
    try:
        with renew(settings, job):
            model = embedding_provider(settings.embedding)
            if job["kind"] in {"ingest", "reindex"}:
                index_document(settings, job, model)
            else:
                ask = Ask.model_validate(job["payload"])
                with connect(settings) as db:
                    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                    evidence = retrieve(db, ask, model, include_page_context=settings.generation == "openai")
                    coverage = db.execute("""SELECT d.filename, v.warnings FROM versions v
                        JOIN documents d ON d.id=v.document_id WHERE v.id=ANY(%s)""", (ask.version_ids,)).fetchall()
                provider = generation_provider(settings.generation)
                result = answer(ask, evidence, provider).model_dump()
                result.update(question=ask.question, version_ids=ask.version_ids, coverage=coverage, provider=settings.generation)
                with connect(settings) as db:
                    if owns(db, job):
                        complete(db, job, result)
    except Exception as error:
        logging.error("Job %s failed (%s)", job["id"], type(error).__name__)
        message = str(error) if isinstance(error, (IndexUnavailable, ProviderError)) else "Processing failed. Check worker configuration and retry."
        with connect(settings) as db:
            if owns(db, job):
                db.execute("UPDATE jobs SET status='failed',error=%s,lease_until=NULL WHERE id=%s", (message, job["id"]))
    return True


def main():
    settings = Settings.load()
    while True:
        if not run_one(settings):
            time.sleep(0.5)


if __name__ == "__main__":
    main()
