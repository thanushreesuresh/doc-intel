from pathlib import Path

from docintel.parsing import parse

def test_table_provenance_and_ocr_coverage():
    items, warnings = parse(Path(__file__).parent / "fixtures/trial.pdf", "native", 4)
    row = next(p for p in items if p.method == "table" and "Group B" in p.text)
    assert row.page == 4
    assert row.region and all(0 <= x <= 1 for x in row.region)
    assert "Week 8" in row.text and "Median latency (ms): 120" in row.text
    assert any(p.page == 3 and p.method == "ocr" for p in items) or any("page 3" in w for w in warnings)



def test_aligned_columns_follow_reading_order():
    items, _ = parse(Path(__file__).parent / "fixtures/comparison.pdf", "native", 1)
    assert [p.text for p in items][:3] == ["Replication", "A second team studied Group B.", "Findings"]


def test_ground_truth_matches_physical_pages():
    import json
    import shutil
    from pypdf import PdfReader

    fixtures = Path(__file__).parent / "fixtures"
    manifest = json.loads((fixtures / "ground_truth.json").read_text())
    assert set(manifest) == {f.name for f in fixtures.glob("*.pdf")}
    for filename, expected in manifest.items():
        pdf = PdfReader(fixtures / filename)
        assert {entry["page"] for entry in expected} == set(range(1, len(pdf.pages) + 1))
        passages, warnings = parse(fixtures / filename, "native", len(pdf.pages))
        for entry in expected:
            page = entry["page"]
            if entry["method"] == "ocr" and not shutil.which("tesseract"):
                assert f"PDF page {page} has no readable evidence." in warnings
                continue
            content = " ".join(p.text for p in passages if p.page == page and p.method == entry["method"])
            assert all(value in content for value in entry["contains"]), (filename, entry, content)
            if "printed_label" in entry:
                assert pdf.pages[page - 1].extract_text().splitlines()[-1] == entry["printed_label"]


def test_mixed_scan_preserves_text_ocr_and_exact_coverage_warning(mixed_scan):
    import shutil
    import pytest

    if not shutil.which("tesseract"):
        pytest.skip("Install Tesseract with English data for the OCR acceptance check")
    passages, warnings = parse(mixed_scan, "native", 5)
    assert any(p.page == 1 and p.method == "text" and p.text == "Trial protocol" for p in passages)
    assert any(p.page == 3 and p.method == "ocr" and "identical clocks" in p.text for p in passages)
    assert warnings == ["PDF page 5 has no readable evidence."]
    assert all(p.page != 5 for p in passages)
