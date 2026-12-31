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
