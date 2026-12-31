from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connect(settings):
    return psycopg.connect(settings.database_url, row_factory=dict_row)


def new_id():
    return str(uuid4())


def enqueue(db, kind, payload, versions):
    job_id = new_id()
    db.execute("INSERT INTO jobs(id, kind, payload) VALUES (%s,%s,%s)", (job_id, kind, Jsonb(payload)))
    with db.cursor() as cursor:
        cursor.executemany("INSERT INTO job_versions VALUES (%s,%s)", [(job_id, v) for v in versions])
    return job_id


def take_job(db):
    # Exhausted jobs must also become visible as failures after process death.
    db.execute("""UPDATE jobs SET status='failed', error='Worker stopped repeatedly. Retry the job.'
                  WHERE status='running' AND lease_until < now() AND attempts >= 3""")
    return db.execute("""
        UPDATE jobs SET status='running', token=%s, attempts=attempts+1,
                        lease_until=now()+interval '2 minutes'
        WHERE id=(SELECT id FROM jobs WHERE status='queued'
                  OR (status='running' AND lease_until < now() AND attempts < 3)
                  ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING *
    """, (new_id(),)).fetchone()


def cleanup_files(settings):
    with connect(settings) as db:
        ids = db.execute("SELECT document_id FROM file_cleanup FOR UPDATE SKIP LOCKED").fetchall()
        for row in ids:
            (settings.files / (row["document_id"] + ".pdf")).unlink(missing_ok=True)
            db.execute("DELETE FROM file_cleanup WHERE document_id=%s", (row["document_id"],))

