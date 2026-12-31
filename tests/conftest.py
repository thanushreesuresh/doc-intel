from pathlib import Path
import tempfile

import pytest

from docintel.config import Settings

PAPERS = Path(__file__).parent / "fixtures"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """Create an isolated PostgreSQL cluster (including pgvector) for this test."""
    from pgserver import get_server
    from alembic.config import Config
    from alembic import command
    # PostgreSQL limits the length of Unix-domain socket paths.
    with tempfile.TemporaryDirectory(prefix="di-") as root:
        server = get_server(Path(root), cleanup_mode="stop")
        url = server.get_uri()
        monkeypatch.setenv("DATABASE_URL", url)
        command.upgrade(Config("alembic.ini"), "head")
        try:
            yield Settings(url, tmp_path / "originals", 2*1024*1024, "native", "test", "test")
        finally:
            server.cleanup()

