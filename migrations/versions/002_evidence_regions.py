"""Preserve optional page-relative coordinates for source inspection."""
from alembic import op

revision = "002_evidence_regions"
down_revision = "001_workspace"


def upgrade():
    op.execute("ALTER TABLE passages ADD COLUMN region double precision[] CHECK (cardinality(region)=4)")


def downgrade():
    op.execute("ALTER TABLE passages DROP COLUMN region")

