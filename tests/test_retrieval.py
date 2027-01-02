import math
import os

import pytest

from docintel.contracts import Ask
from docintel.db import connect
from docintel.retrieval import BgeEmbeddings, TestEmbeddings as LexicalEmbeddings, passage_chunks, retrieve


def test_long_passages_keep_id_headers_and_all_body_tokens():
    model = LexicalEmbeddings()
    words = [f"token{i}" for i in range(480)]
    for method in ("text", "table"):
        text = "Group: B | Notes: " + " ".join(words)
        record = {"id": "source-row", "method": method, "text": text}
        chunks = passage_chunks(record, model)
        assert len(chunks) > 1
        assert {pid for pid, _ in chunks} == {"source-row"}
        assert all(len(chunk.split()) <= 160 for _, chunk in chunks)
        if method == "table":
            assert all(chunk.startswith("Columns: Group | Notes ") for _, chunk in chunks)
        assert [word for _, chunk in chunks for word in chunk.split() if word.startswith("token")] == words


@pytest.mark.skipif(os.getenv("DOCINTEL_TEST_BGE") != "1", reason="requires cached BGE model")
def test_offline_model_and_scoped_hybrid_retrieval(workspace, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    model = BgeEmbeddings()
    answer = "The physician prescribed acetaminophen to alleviate pain."
    distractors = [
        "Ocean currents distribute heat.", "Jupiter has a large red spot.",
        "The bakery opens every Tuesday.", "The bridge has three arches.",
        "Guitars require regular tuning.", "A marathon spans 42 kilometers.",
        "The painter mixed yellow pigments.", "Orchids grow on tree branches.",
        "Insulation reduces winter heating costs.", "The recipe calls for two onions.",
    ]
    documents = [answer, *distractors]
    vectors = model.embed_documents(documents)
    assert all(len(v) == 384 and all(map(math.isfinite, v)) for v in vectors)
    for actual, expected in zip(model.embed_documents([documents[-1], documents[0]]),
                                [vectors[-1], vectors[0]], strict=True):
        assert actual == pytest.approx(expected, abs=1e-5)
    long_row = {"id": "row", "method": "table", "text": "Group: B | Notes: " + "electroencephalography " * 200}
    chunks = passage_chunks(long_row, model)
    assert len(chunks) > 1
    assert all(text.startswith("Columns: Group | Notes\n") and
               len(model.model.tokenizer.encode(text)) <= model.model.max_seq_length for _, text in chunks)
    with connect(workspace) as db:
        for vid in ("paper", "excluded"):
            db.execute("INSERT INTO documents(id,digest,filename) VALUES (%s,%s,%s)", (vid, vid, vid + ".pdf"))
            db.execute("INSERT INTO versions(id,document_id,pages,parser,indexed_with) VALUES (%s,%s,1,'native',%s)",
                       (vid, vid, model.revision))
            for i, (text, vector) in enumerate(zip(documents, vectors, strict=True)):
                pid = f"{vid}-{i}"
                db.execute("INSERT INTO passages VALUES (%s,%s,1,'',%s,'text',NULL)", (pid, vid, text))
                db.execute("INSERT INTO chunks(passage_id,text,embedding) VALUES (%s,%s,%s::vector)",
                           (pid, text, str(vector)))
        for question in ("acetaminophen", "Which medicine did the doctor give for the patient's discomfort?"):
            hits = retrieve(db, Ask(question=question, version_ids=["paper"]), model)
            assert hits[0].id == "paper-0"
            assert all(hit.version_id == "paper" for hit in hits)
