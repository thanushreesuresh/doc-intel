from io import BytesIO
from pathlib import Path
import pytest
from docintel.storage import InvalidPDF, stage_pdf

PDF = (Path(__file__).parent / "fixtures/trial.pdf").read_bytes()


def test_staging_roundtrip_and_cleanup(tmp_path):
    with stage_pdf(BytesIO(PDF), tmp_path, len(PDF)) as (path, digest, pages):
        assert path.read_bytes() == PDF and len(digest) == 64 and pages == 4
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("body,limit", [(b"not PDF", 100), (PDF, 100)])
def test_rejection_cleans_staging(tmp_path, body, limit):
    with pytest.raises(InvalidPDF), stage_pdf(BytesIO(body), tmp_path, limit):
        pytest.fail("rejected content was accepted")
    assert not list(tmp_path.iterdir())



def test_encrypted_pdf_rejected_before_storage(tmp_path):
    from pypdf import PdfWriter
    with PdfWriter() as writer:
        writer.add_blank_page(width=100, height=100)
        writer.encrypt("test-fixture")
        buf = BytesIO()
        writer.write(buf)
    buf.seek(0)
    with pytest.raises(InvalidPDF, match="encryption"), stage_pdf(buf, tmp_path, 10000):
        pytest.fail("encrypted content was accepted")
    assert not list(tmp_path.iterdir())
