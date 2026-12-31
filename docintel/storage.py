from contextlib import contextmanager
import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile

from pypdf import PdfReader
from pypdf.errors import PyPdfError


class InvalidPDF(ValueError):
    pass


@contextmanager
def stage_pdf(stream, directory, limit):
    directory.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with NamedTemporaryFile(dir=directory, prefix="upload-", delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with path.open("wb") as out:
            while block := stream.read(128 * 1024):
                size += len(block)
                if size > limit:
                    raise InvalidPDF("PDF exceeds the upload limit.")
                digest.update(block)
                out.write(block)
        try:
            with path.open("rb") as file:
                if file.read(5) != b"%PDF-":
                    raise InvalidPDF("Choose a PDF file.")
                reader = PdfReader(file)
                if reader.is_encrypted:
                    raise InvalidPDF("Remove PDF encryption before uploading.")
                pages = len(reader.pages)
                if not 1 <= pages <= 1000:
                    raise InvalidPDF("Choose a PDF with 1 to 1,000 pages.")
        except (PyPdfError, IndexError, KeyError, OSError) as error:
            raise InvalidPDF("Could not read this PDF.") from error
        yield path, digest.hexdigest(), pages
    finally:
        path.unlink(missing_ok=True)

