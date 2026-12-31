"""Map source items to physical pages before sending any text to retrieval."""
from dataclasses import dataclass
from functools import lru_cache
import re
import shutil
import subprocess


@dataclass(frozen=True)
class Passage:
    page: int
    section: str
    text: str
    method: str
    region: tuple[float, float, float, float] | None = None


def table_lines(rows):
    if not rows:
        return
    headers = [str(cell or "").strip() for cell in rows[0]]
    for index, row in enumerate(rows[1:], 1):
        pairs = [f"{key}: {str(value).strip()}" for key, value in zip(headers, row) if value]
        if pairs:
            yield index, " | ".join(pairs)


def column_text(layout):
    """Read aligned multi-column runs down each column before moving right."""
    columns = []
    for line in layout.splitlines():
        parts = [part for part in re.split(r" {4,}", line.strip()) if part]
        if not parts:
            continue
        if len(parts) != len(columns):
            for column in columns:
                yield from column
            columns = [[] for _ in parts]
        for column, part in zip(columns, parts):
            if not part.isdecimal():
                column.append(part)
    for column in columns:
        yield from column


def read_native(path):
    """Low-resource profile used in the integration suite. Detect ruled tables locally."""
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            tables = page.find_tables()
            for table in tables:
                for index, line in table_lines(table.extract()):
                    left, top, right, bottom = table.rows[index].bbox
                    box = (left/page.width, top/page.height, right/page.width, bottom/page.height)
                    yield Passage(number, "Table", line, "table", box)
            body = page
            for table in tables:
                body = body.outside_bbox(table.bbox)
            text = body.extract_text(layout=True) or ""
            for line in column_text(text):
                yield Passage(number, "", line, "text")
            if not text.strip() and not tables and shutil.which("tesseract"):
                from io import BytesIO
                image = BytesIO()
                page.to_image(resolution=180).original.save(image, format="PNG")
                result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng"],
                                        input=image.getvalue(), capture_output=True, timeout=90)
                if result.returncode == 0 and (ocr := result.stdout.decode().strip()):
                    yield Passage(number, "", ocr, "ocr")


@lru_cache(maxsize=1)
def converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    opts = PdfPipelineOptions(do_ocr=True, do_table_structure=True,
                              ocr_options=TesseractCliOcrOptions(lang=["eng"]))
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})


def read_docling(path):
    result = converter().convert(path)
    section = ""
    for item, _ in result.document.iterate_items():
        provenance = getattr(item, "prov", [])
        if not provenance:
            continue
        if len({p.page_no for p in provenance}) != 1:
            # Never attribute a multi-page item to a guessed page.
            continue
        page = provenance[0].page_no
        size = result.document.pages[page].size
        box = provenance[0].bbox.to_top_left_origin(size.height).normalized(size).as_tuple()
        label = item.label.value
        if label in {"section_header", "title"}:
            section = item.text
        if label == "table":
            rows = [[cell.text for cell in row] for row in item.data.grid]
            for _, line in table_lines(rows):
                yield Passage(page, section, line, "table", box)
        elif label not in {"page_footer", "page_header"} and (text := getattr(item, "text", "").strip()):
            yield Passage(page, section, text, "docling", box)


def parse(path, parser, pages):
    readers = {"docling": read_docling, "native": read_native}
    passages = list(readers[parser](path))
    readable = {p.page for p in passages}
    warnings = [f"PDF page {n} has no readable evidence." for n in range(1, pages + 1) if n not in readable]
    return passages, warnings

