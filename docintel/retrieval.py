from collections import defaultdict
from functools import lru_cache
import hashlib
import re

from docintel.contracts import Evidence


def passage_chunks(record, model):
    """Keep citation IDs on every chunk and repeat column names for split rows."""
    text = record["text"]
    chunks = model.chunks(text)
    if record["method"] == "table" and len(chunks) > 1:
        headers = [cell.partition(":")[0] for cell in text.split(" | ") if ":" in cell]
        if headers:
            chunks = model.chunks(text, context="Columns: " + " | ".join(headers))
    return [(record["id"], chunk) for chunk in chunks]


class TestEmbeddings:
    """Offline lexical vectors for CI. No downloaded model or semantic inference."""
    revision = "test-hash-128-v1"

    def chunks(self, text, *, context=""):
        tokens = text.split()
        header = context.split()[:80]
        size = 160 - len(header)
        return [" ".join(header + tokens[i:i+size]) for i in range(0, len(tokens), size)]

    def embed_query(self, text):
        vector = [0.0] * 128
        for token in re.findall(r"\w+", text.lower()):
            slot = int.from_bytes(hashlib.blake2s(token.encode(), digest_size=2).digest(), "big")
            vector[slot % len(vector)] += 1
        return vector

    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]


class BgeEmbeddings:
    revision = "BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        name, revision = self.revision.split("@")
        self.model = SentenceTransformer(name, revision=revision, device="cpu")

    def chunks(self, text, *, context=""):
        tokenizer = self.model.tokenizer
        limit = self.model.max_seq_length - tokenizer.num_special_tokens_to_add()

        def offsets(value):
            return tokenizer(value, add_special_tokens=False, truncation=False,
                             return_offsets_mapping=True, verbose=False)["offset_mapping"]

        header = offsets(context)
        if len(header) > limit // 2:
            context = context[:header[limit // 2 - 1][1]]
        prefix = context + "\n" if context else ""
        size = limit - len(offsets(prefix))
        tokens = offsets(text)
        chunks = []
        start = 0
        while start < len(tokens):
            end = min(start + size, len(tokens))
            chunk = prefix + text[tokens[start][0]:tokens[end - 1][1]]
            # A WordPiece at the start of a new slice can tokenize differently.
            while len(offsets(chunk)) > limit:
                end -= 1
                chunk = prefix + text[tokens[start][0]:tokens[end - 1][1]]
            chunks.append(chunk)
            start = end
        return chunks

    def embed_documents(self, texts):
        return self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False).tolist()

    def embed_query(self, text):
        return self.embed_documents(["Represent this sentence for searching relevant passages: " + text])[0]


@lru_cache(maxsize=2)
def embedding_provider(name):
    return {"test": TestEmbeddings, "bge": BgeEmbeddings}[name]()


class IndexUnavailable(RuntimeError):
    pass


def retrieve(db, ask, model, *, include_page_context=False):
    versions = db.execute("SELECT indexed_with FROM versions WHERE id=ANY(%s)",
                          (ask.version_ids,)).fetchall()
    if len(versions) != len(set(ask.version_ids)) or any(v["indexed_with"] != model.revision for v in versions):
        raise IndexUnavailable("The selected index is unavailable for this embedding model. Reindex the PDFs.")
    query = " OR ".join(re.findall(r"\w+", ask.question)[:80])
    lexical = db.execute("""
        SELECT id FROM passages, websearch_to_tsquery('english', %s) q
        WHERE version_id=ANY(%s) AND to_tsvector('english', text) @@ q
        ORDER BY ts_rank_cd(to_tsvector('english', text), q) DESC, id LIMIT 24
    """, (query, ask.version_ids)).fetchall()
    semantic = db.execute("""
        WITH scoped AS MATERIALIZED (
            SELECT p.id, c.embedding FROM chunks c JOIN passages p ON p.id=c.passage_id
            WHERE p.version_id=ANY(%s)
        )
        SELECT id FROM scoped GROUP BY id
        ORDER BY min(embedding <=> %s::vector), id LIMIT 24
    """, (ask.version_ids, str(model.embed_query(ask.question)))).fetchall()
    scores = defaultdict(float)
    for ranking in (lexical, semantic):
        for rank, row in enumerate(ranking, 1):
            scores[row["id"]] += 1 / (60 + rank)
    ids = sorted(scores, key=scores.get, reverse=True)[:8]
    rows = db.execute("""
        SELECT p.*, d.filename FROM passages p JOIN versions v ON v.id=p.version_id
        JOIN documents d ON d.id=v.document_id WHERE p.id=ANY(%s)
    """, (ids,)).fetchall()
    by_id = {r["id"]: Evidence.model_validate(r) for r in rows}
    ranked = [by_id[key] for key in ids]
    if not include_page_context:
        return ranked

    # The native parser indexes printed lines. A continuation can have no terms
    # in common with the question. Include complete short pages as citable context.
    native_ids = {row["id"] for row in rows if row["method"] == "text"}
    pages = dict.fromkeys((e.version_id, e.page) for e in ranked if e.id in native_ids)
    for version, page in list(pages)[:2]:
        context = db.execute("""
            WITH page_lines AS (
                SELECT p.*, d.filename FROM passages p JOIN versions v ON v.id=p.version_id
                JOIN documents d ON d.id=v.document_id
                WHERE p.version_id=%s AND p.page=%s AND p.method='text'
            )
            SELECT l.* FROM page_lines l
            WHERE (SELECT count(*) <= 80 AND sum(length(text)) <= 6000 FROM page_lines)
            ORDER BY (SELECT min(c.id) FROM chunks c WHERE c.passage_id=l.id), l.id
        """, (version, page)).fetchall()
        for row in context:
            if row["id"] not in by_id:
                ranked.append(Evidence.model_validate(row))
    return ranked
