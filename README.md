# DocIntel

A local research workspace for uploading PDFs, asking questions within a selection of documents, and inspecting the physical PDF page behind each answer. By default, Milestone 1 runs with a deterministic, extractive test adapter. It returns matching source passages, including contextualized table rows, and reports an evidence gap when it cannot verify a match.

## Run the local workspace

With Docker Engine and Compose v2 installed, run the following from the repository root.

```sh
docker compose up --build
```

Open [the local workspace](http://127.0.0.1:8000). The first build downloads software dependencies. The worker downloads and caches the public Docling and BGE model weights on first use. It uses local Docling extraction, Tesseract OCR, semantic embeddings, PostgreSQL with pgvector, and the test generation adapter. No API credential is required. Original PDFs and database records persist in named volumes across `docker compose down` and restart. The database is internal to Compose.

### Try the citation journey

1. Upload `tests/fixtures/trial.pdf` and `tests/fixtures/comparison.pdf` together.
2. Wait for **ready**, then select **trial.pdf** only.
3. Ask **What was Group B's median latency at week 8?** The answer gives 120 ms for Group B at week 8. Its reference appears below the answer, and the source panel opens the original passage and page.
4. Select **trial.pdf, PDF p. 4** to revisit the source. The source panel shows the excerpt and highlights its region on the original fourth page. Its printed page label is 2.
5. Change the question to **What was Group B's median latency at week 12?** The test adapter reports an evidence gap. Unreadable pages are listed separately.

Duplicate bytes reuse the same document and ingestion job. Retry a failed upload or indexing job from the library. Deleting a document also invalidates answers that used it. The default file limit is 32 MiB and 1,000 pages. The app is intended for a single user on loopback.

## Lightweight test profile

For a smaller install, the lightweight worker uses pdfplumber, optional Tesseract OCR, and deterministic hashed word features for retrieval. It reads actual PDFs and uses the same database, worker, Q&A verifier, and browser interface. Start it in a separate Compose project to keep the two libraries and indexes independent.

```sh
docker compose -p docintel-lite -f compose.yaml -f compose.lite.yaml up --build
```

Run one workspace at a time on port 8000. If you change embedding models for an existing library, queue a reindex in that workspace. It preserves source IDs and switches embeddings atomically after each successful build.

```sh
docker compose exec worker python -m docintel.reindex
```

## OpenAI Q&A

To opt in to hosted answers, keep `OPENAI_API_KEY` in the private, ignored project-root `.env` file. The OpenAI overlay mounts this file read-only in the worker. The worker sends the question and retrieved passage text to OpenAI, then checks each proposed claim against its cited passages in a separate request. DocIntel resolves citation IDs and page numbers locally. Provider errors appear as failed jobs and can be retried.

```sh
docker compose -f compose.yaml -f compose.openai.yaml up --build
```

For the lightweight parser and embeddings, add `-f compose.lite.yaml` before the OpenAI overlay. The model defaults to `gpt-5.4-mini`. Set `OPENAI_MODEL` in the backend environment or root `.env` to choose another Responses API model that supports structured output. For a directly launched API and worker, set `GENERATION_PROVIDER=openai` for both. The default remains `test`.

## Verification

Use Python 3.12, Node 24 and pnpm 11.25.0. The integration suite provisions a disposable PostgreSQL/pgvector cluster via pgserver. Run it on a supported Linux or macOS host. Tesseract with English language data enables OCR in the lightweight parser. Without it, a scanned page with no text yields a coverage warning.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-test.txt
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run test
pnpm --dir frontend run build
python -m playwright install chromium
python -m pytest -q
```

To repeat the browser journey with the full local model stack, install CPU PyTorch, the packages in `requirements-models.txt`, and Tesseract, then run `DOCINTEL_E2E_MODELS=1 python -m pytest tests/test_browser.py`. The first model run downloads weights.

Use `python -m pytest -m "not browser"` for the backend suite. The browser test starts a separate API and worker and renders the built frontend. To save its desktop screenshot, set `DOCINTEL_TEST_SCREENSHOT` to an output PNG path.

### Clean Docker Compose acceptance test

From the repository root, use a unique project name and an automatically assigned loopback port. With the Python test dependencies and Playwright Chromium installed, the following runs the browser journey against the containers and removes that test project's volumes when the shell exits.

```sh
(
  set -eu
  export COMPOSE_PROJECT_NAME="docintel-check-$(python -c 'import uuid; print(uuid.uuid4().hex)')"
  export COMPOSE_FILE=compose.yaml:compose.lite.yaml DOCINTEL_PORT=0
  trap 'docker compose down --volumes' EXIT
  docker compose up -d --build --wait
  export DOCINTEL_COMPOSE_URL="http://$(docker compose port api 8000)"
  python -m pytest -q tests/test_browser.py::test_clean_compose_workspace
)
```

Use `COMPOSE_FILE=compose.yaml` and `DOCINTEL_E2E_MODELS=1` for the Docling/BGE worker. To check exact-term and paraphrased retrieval offline, install the model dependencies and cache the pinned BGE revision, then run `HF_HUB_OFFLINE=1 DOCINTEL_TEST_BGE=1 python -m pytest -q tests/test_retrieval.py`.

## Code map

| Area | Entry point |
| --- | --- |
| Upload, library, evidence, question and job API | `docintel/api.py` |
| Job leases, atomic publication and retries | `docintel/db.py`, `docintel/worker.py` |
| Parsing and scoped hybrid retrieval | `docintel/parsing.py`, `docintel/retrieval.py` |
| Provider interfaces and claim checks | `docintel/contracts.py`, `docintel/answering.py` |
| Workspace and source viewer | `frontend/src/` |
| Approved architecture and later milestones | [Build guide](docs/BUILD_GUIDE.md) |

The API exposes interactive documentation at [localhost:8000/docs](http://127.0.0.1:8000/docs). To run the isolated live test on the synthetic trial fixture, use `DOCINTEL_LIVE_OPENAI=1 python -m pytest -q -s tests/test_live_openai.py`. To see the same live answer followed by the reference in Chromium, run `DOCINTEL_BROWSER_OPENAI=1 python -m pytest -q tests/test_browser.py::test_upload_question_and_cited_page`. Both live checks make billable API calls. The standard suite runs without a key. The extractive test adapter is deliberately conservative and does not measure general-purpose model answer quality.
