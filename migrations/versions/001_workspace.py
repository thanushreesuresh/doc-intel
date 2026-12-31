"""Single-user document library, versioned evidence, and durable work queue."""
from alembic import op

revision = "001_workspace"
down_revision = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        CREATE TABLE documents (
            id text PRIMARY KEY, digest text UNIQUE NOT NULL, filename text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE versions (
            id text PRIMARY KEY, document_id text NOT NULL REFERENCES documents ON DELETE CASCADE,
            pages integer NOT NULL CHECK (pages > 0), parser text NOT NULL,
            indexed_with text, warnings jsonb NOT NULL DEFAULT '[]'
        );
        CREATE TABLE passages (
            id text PRIMARY KEY, version_id text NOT NULL REFERENCES versions ON DELETE CASCADE,
            page integer NOT NULL CHECK (page > 0), section text NOT NULL, text text NOT NULL,
            method text NOT NULL
        );
        CREATE INDEX passages_version ON passages(version_id);
        CREATE INDEX passages_fts ON passages USING gin(to_tsvector('english', text));
        CREATE TABLE chunks (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            passage_id text NOT NULL REFERENCES passages ON DELETE CASCADE,
            embedding vector NOT NULL, text text NOT NULL
        );
        CREATE INDEX chunks_passage ON chunks(passage_id);
        CREATE TABLE jobs (
            id text PRIMARY KEY, kind text NOT NULL, payload jsonb NOT NULL,
            status text NOT NULL DEFAULT 'queued', token text, lease_until timestamptz,
            attempts integer NOT NULL DEFAULT 0, error text, result jsonb,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX jobs_queue ON jobs(status, created_at);
        CREATE TABLE job_versions (
            job_id text NOT NULL REFERENCES jobs ON DELETE CASCADE,
            version_id text NOT NULL REFERENCES versions ON DELETE CASCADE,
            PRIMARY KEY(job_id, version_id)
        );
        CREATE INDEX job_versions_source ON job_versions(version_id);
        CREATE TABLE file_cleanup (document_id text PRIMARY KEY);
    """)


def downgrade():
    op.execute("DROP TABLE file_cleanup, job_versions, jobs, chunks, passages, versions, documents")

