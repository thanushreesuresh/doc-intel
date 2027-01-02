"""Enforce evidence references on stored question results, including existing answers."""
from alembic import op

revision = "003_claim_evidence"
down_revision = "002_evidence_regions"


def upgrade():
    op.execute("""
        CREATE TABLE claim_evidence (
            job_id text NOT NULL REFERENCES jobs ON DELETE CASCADE,
            claim_number integer NOT NULL CHECK (claim_number >= 1),
            passage_id text NOT NULL REFERENCES passages(id),
            PRIMARY KEY (job_id, claim_number, passage_id)
        );
        CREATE INDEX claim_evidence_passage ON claim_evidence(passage_id);
        CREATE FUNCTION answer_links(answer jsonb)
        RETURNS TABLE(claim_number integer, passage_id text)
        LANGUAGE sql IMMUTABLE AS $$
            SELECT DISTINCT n::integer, citation->>'id'
            FROM jsonb_array_elements(answer->'claims') WITH ORDINALITY AS claims(claim, n)
            CROSS JOIN LATERAL jsonb_array_elements(claim->'citations') AS citation
        $$;
        CREATE FUNCTION sync_answer_links() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM claim_evidence WHERE job_id = NEW.id;
            INSERT INTO claim_evidence SELECT NEW.id, links.* FROM answer_links(NEW.result) links;
            RETURN NEW;
        END $$;
        CREATE TRIGGER question_result_links AFTER INSERT OR UPDATE OF result ON jobs
            FOR EACH ROW WHEN (NEW.kind = 'question') EXECUTE FUNCTION sync_answer_links();
        INSERT INTO claim_evidence
            SELECT jobs.id, links.* FROM jobs CROSS JOIN LATERAL answer_links(result) links
            WHERE kind = 'question';
    """)


def downgrade():
    op.execute("""
        DROP TRIGGER question_result_links ON jobs;
        DROP FUNCTION sync_answer_links();
        DROP FUNCTION answer_links(jsonb);
        DROP TABLE claim_evidence;
    """)
