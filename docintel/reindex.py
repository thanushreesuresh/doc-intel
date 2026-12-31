"""Queue a fresh embedding index for every ready source, preserving citation IDs."""
from docintel.config import Settings
from docintel.db import connect, enqueue


def main():
    with connect(Settings.load()) as db:
        versions = db.execute("SELECT id FROM versions WHERE indexed_with IS NOT NULL ORDER BY id FOR UPDATE").fetchall()
        for row in versions:
            vid = row["id"]
            active = db.execute("""SELECT 1 FROM jobs JOIN job_versions ON job_id=id
                WHERE version_id=%s AND kind='reindex' AND status IN ('queued','running')""", (vid,)).fetchone()
            if not active:
                print(enqueue(db, "reindex", {"version_id": vid}, [vid]))


if __name__ == "__main__":
    main()

