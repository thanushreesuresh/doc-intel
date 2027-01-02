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


@pytest.fixture
def mixed_scan(tmp_path):
    """Keep the trial's readable scan and append an image-only, obscured page."""
    from io import BytesIO
    from PIL import Image
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    image_page = BytesIO()
    canvas = Canvas(image_page)
    canvas.drawImage(ImageReader(Image.new("L", (300, 100), 32)), 60, 600, 300, 100)
    canvas.save()
    writer = PdfWriter()
    writer.append(PAPERS / "trial.pdf")
    writer.add_page(PdfReader(image_page).pages[0])
    path = tmp_path / "mixed.pdf"
    writer.write(path)
    return path
