# DocIntel build guide

**Milestone 1 complete — Upload and cited Q&A.** The acceptance tests cover upload, OCR coverage, worker recovery, scoped retrieval, claim verification, and opening the physical source page. The test adapter and live OpenAI browser journeys both returned 120 ms for Group B at week 8 and identified the missing week 12 result. The same browser journey passed on fresh Docker Compose volumes with both the lightweight worker and the default Docling/BGE worker. Later milestones remain planned. [Startup and verification commands](../README.md#verification)

## 1. What the first release should do

A researcher uploads a collection of English-language papers and technical PDFs to a local workspace. They can ask what a paper found, how two studies differ, or where a statistic came from. Selecting a citation opens the original PDF on the relevant page with the supporting excerpt alongside it.

Build that interaction first. Then reuse the same source records for summaries, structured extractions, comparisons, research-gap hypotheses, reports, knowledge graphs, and multi-step analysis. An answer can be partial. Missing or unreadable evidence must be visible to the researcher.

**Operating assumptions.** One user on localhost, with persistent local storage and optional use of a hosted generation provider. Local parsing, OCR, indexing, and document management work after the required model assets have been downloaded. Generative features require a configured provider. Team accounts, public sharing, and interpretation of evidence available only in figures are future work.

## 2. Technology choices

| Responsibility | Selected technology | Reason for this project |
| --- | --- | --- |
| Browser workspace | React, TypeScript, Vite | The PDF viewer, selection controls, and evidence panels are interactive. Vite produces static assets that FastAPI can serve alongside its API. |
| PDF display | PDF.js | Open the stored original at a specific physical page. A user can check a claim even when OCR or reading order is imperfect. [PDF.js](https://mozilla.github.io/pdf.js/) |
| API and contracts | Python, FastAPI, Pydantic | Validate API payloads and model outputs against explicit types. Use FastAPI's OpenAPI schema as the frontend contract. |
| Parsing | Docling with Tesseract OCR | Preserve section hierarchy, reading order, table cells, and page provenance. OCR handles pages without usable embedded text. [Docling document model](https://docling-project.github.io/docling/concepts/docling_document/) |
| Database and files | PostgreSQL, pgvector, SQLAlchemy, Alembic, local filesystem | Keep source records, search indexes, jobs, and results together. Store original PDF bytes in a mounted data directory. Full-text and vector search can share the same document filters. [pgvector](https://github.com/pgvector/pgvector) |
| Embeddings | Sentence Transformers with `BAAI/bge-small-en-v1.5` locally | An English retrieval model gives a concrete starting point for evaluation. Pin its revision and use its documented query formatting and input length. [Model card](https://huggingface.co/BAAI/bge-small-en-v1.5) |
| Generation | OpenAI through a server-side adapter, model ID supplied by configuration | Summarization, extraction, and verification call the same typed interface. A fake adapter supplies deterministic test responses. |
| Background processing | Python worker with a PostgreSQL job table | A durable lease, retry count, and checkpoints let the worker resume long jobs without adding a separate queue service. |
| Graph and export | Cytoscape.js and Markdown | The browser can render a concept graph directly from relational node and edge records. Markdown reports can include human-readable filenames, page numbers, and excerpts. [Cytoscape.js](https://js.cytoscape.org/) |
| Local delivery and tests | Docker Compose, pytest, Vitest, React Testing Library, Playwright | Run one local stack. Test extraction and retrieval separately from browser navigation and external model behavior. |

## 3. Architecture and evidence flow

```mermaid
flowchart LR
    UI["React workspace and PDF.js"] --> API["FastAPI"]
    API --> Files["Local PDF originals"]
    API --> DB["PostgreSQL and pgvector"]
    Worker["Python worker"] -->|"claim jobs and save results"| DB
    Worker -->|"read originals"| Files
    Worker --> Parser["Docling and OCR"]
    Worker --> Embed["Local embedding adapter"]
    Worker --> Gen["Generation adapter"]
    Gen --> Cloud["Hosted model"]
```

The API accepts uploads, enqueues jobs, and serves completed results, evidence, and PDF bytes. The UI polls jobs for progress. The worker runs parsing and analysis. Only the generation adapter sends research content off the machine. Its payload includes the task or user question, required schema, and selected evidence. A whole-paper summary can send all readable sections over several calls. Keep API credentials on the server and omit document text, prompts, and keys from ordinary logs.

### Source and result records

| Record | What to retain |
| --- | --- |
| Document and version | Display name, content digest, stored file key, page count, processing state, parser revision, and active source version. A parser change creates a new source version because text offsets may move. |
| Page, section, evidence | One-based physical PDF page number, optional printed page label, extraction method, coverage warning, heading path, stable passage ID within the version, and exact text. Store page-local spans and available bounding boxes. For tables preserve header, row label, value, and unit with their provenance. |
| Retrieval chunk and embedding | Chunk text, ordered source passage IDs, tokenizer/model revision, and index generation. A chunk can supply context from multiple passages, while a citation points to the specific passage supporting a claim. |
| Job and step | Operation, selected source versions, state, progress, lease expiry, attempts, checkpoint, and safe error message. Write a step result and its completion marker in one transaction. |
| Analysis and claim | Analysis kind, question or requested sections, source versions, model and prompt revisions, structured claims, evidence IDs, and coverage. Label author statements and analyst inferences separately. |
| Concept and relation | Display name, source-defined aliases, relation type, direction, and supporting claim IDs. Each displayed edge resolves to source passages. |

### Worked citation example

Use this **synthetic fixture** in the first milestone. On physical page 4 of `trial.pdf`, a table lists “Group B”, “Week 8”, and “Median latency (ms)” with value “120”. A question asks for Group B's median latency at week 8.

1. Ingestion stores the table evidence with its row and column context and associates it with page 4.
2. Retrieval returns that evidence within the selected paper. The generator proposes “Group B's median latency at week 8 was 120 ms” with the supplied evidence ID.
3. The server checks that the ID belongs to this run and that the cited evidence supports the group, time, metric, value, and unit. It resolves the ID to `trial.pdf, PDF p. 4`. The browser opens page 4 and displays the table excerpt.
4. Ask the same question for week 12. When no selected source reports it, return an evidence gap. This case catches a plausible answer that cites the right page for the wrong measurement.

### API and provider boundaries

| Interface | Intended contract |
| --- | --- |
| Document library | `POST /api/documents` takes one PDF and returns its document, version, and ingestion job IDs. The UI submits one request per selected file so a failed upload can be retried independently. `GET /api/documents` lists status and coverage. `DELETE /api/documents/{id}` removes the document from the workspace. |
| Reading sources | `GET /api/versions/{id}/file` serves the stored PDF. `GET /api/evidence/{id}` returns the version, physical page, excerpt, and any coordinates. Printed page labels are secondary display information. |
| Requesting analysis | `POST /api/analyses` takes a kind, explicit version IDs, and kind-specific input. Kinds are `question`, `summary`, `extract`, `compare`, `graph`, and `investigate`. Return HTTP 202 and a job ID. Require at least two distinct documents for comparison. |
| Jobs and results | `GET /api/jobs/{id}` returns progress, terminal error or result ID. `POST /api/jobs/{id}/retry` requeues a recoverable failure. `GET /api/analyses/{id}` returns typed results with coverage and citations. `GET /api/analyses/{id}/report.md` exports a completed analysis. |
| Generation | `GenerationProvider.generate(task, evidence, output_schema, budget)` returns validated data, model identity, and usage or a typed error. Keep SDK objects, authentication, and provider-specific error handling inside the adapter. |
| Embeddings | `EmbeddingProvider.embed_documents(texts)` and `embed_query(text)` return compatible vectors. The adapter declares model revision, dimension, and preprocessing. Build and validate a new index generation before switching reads after a model change. |

For every generated factual claim, first check citation membership, version, and exact excerpt against storage. Then check the meaning against the cited evidence. Match numbers and units deterministically where possible and use a separate claim-support judgment for prose. If support fails, omit the claim and record the gap. Distinguish `answered`, `partial`, and `insufficient_evidence` from a provider or indexing failure. Human-reviewed evaluations measure the errors these checks miss.

## 4. Step-by-step task backlog

Each row is one reviewable change. **Needs** lists prerequisite task IDs. Tasks can proceed in parallel as soon as their prerequisites are available. A frontend task uses fixture API responses, a provider consumer uses a fake adapter, and a database task uses an isolated PostgreSQL instance. The final task of each milestone deliberately connects the parts.

### Milestone 1 — From upload to a cited answer

| ID | Needs | Deliverable | Test that closes the task |
| --- | --- | --- | --- |
| F01 | — | Define Pydantic contracts and example payloads for documents, jobs, evidence, analyses, and provider ports. | Validate one success, partial answer, abstention, and failed job. Reject a factual claim with an empty evidence list. |
| F02 | — | Create synthetic PDF fixtures and a ground-truth manifest. Include the latency table, a printed-page offset, two columns, a scanned page, and a second paper. | Inspect each expected page manually. A manifest check resolves every filename and physical page. |
| F03 | F01 | Start the FastAPI service with a health route, server-side settings, and a test client. | The service starts without an AI key and the health endpoint returns 200. |
| F04 | F01 | Create the React + Vite shell with library and reading views and a typed API client. | A component test navigates between the views using fixture responses. |
| F05 | F01 | Create migrations for document versions, evidence, jobs, analyses, and claim links. Enable pgvector. | Apply migrations to an empty test database. A foreign-key check rejects an orphan evidence link. |
| D01 | F02 | Implement streamed PDF validation and local file storage with generated file keys. | Save and reopen a valid PDF byte-for-byte. Reject a malformed, encrypted, or oversized file and clean up staging. |
| D02 | F03, F05, D01 | Implement upload, list, and original-file endpoints. Enqueue ingestion with the version record. | Upload identical bytes twice and get one stored document and one active ingestion job. Download matches the original. |
| D03 | F05 | Implement the worker job lease and retry policy. | Two workers cannot claim the same live lease. After simulated expiry, a replacement worker resumes and a stale worker cannot commit. |
| D04 | D03, F03 | Expose job status and retry endpoints with safe error details. | A failed job can be requeued once per retry request sequence. A completed job cannot be accidentally rerun by retry. |
| D05 | F02 | Convert a text PDF to ordered sections, page-local evidence, and contextualized table cells. | In the two-column fixture, headings and paragraphs follow reading order. The latency value retains group, time, and unit. |
| D06 | D05 | Add OCR fallback and per-page coverage warnings. | A mixed PDF retains native text on one page, reads an image-only page, and flags an illegible page. |
| D07 | D06, D03, D02 | Connect parsing jobs to versioned persistence. Publish evidence only after ingestion commits. | Interrupt and retry a parse. The final version contains one copy of each passage and preserves its coverage warnings. |
| D08 | F04 | Build multi-upload, library status, retry, and delete controls. | Mock three file uploads with one failure. Retrying that file preserves the other two results. |
| D09 | F05, F03 | Implement evidence lookup scoped to source version. | An evidence lookup returns the stored excerpt and physical page. A missing ID returns 404. |
| D10 | F04, F02 | Build the PDF.js viewer and citation-click interaction. | A citation to physical page 4 opens page 4 even when its printed label is “2”. Show the excerpt when coordinates are unavailable. |
| D11 | D02, D03 | Implement deletion and cleanup of document-owned and dependent results. | Delete during a leased job. The file and derived records are eventually removed, a stale worker cannot republish them, and unrelated papers remain available. |
| R01 | D05 | Split evidence into section-aware retrieval chunks within the embedding tokenizer limit. | A long section splits without losing source IDs. A split table repeats its headers as context. |
| R02 | F01 | Implement local query and document embeddings behind the embedding port. | With the model cached, embed a fixed batch offline. Check dimensions, finite values, and consistent ordering. |
| R03 | R01, R02, D07 | Build per-version text and vector indexes and switch index generations atomically. | Reindex with a changed fake embedding dimension. Queries use one compatible generation throughout, including on build failure. |
| R04 | R03 | Combine full-text and cosine-similarity results using reciprocal rank fusion within explicit document filters. | An exact technical term and a paraphrased question both retrieve their labeled evidence. An unselected paper never appears. |
| Q01 | F01 | Add configurable OpenAI and fake generation adapters. Map timeouts, rate limits, and schema errors. | Run adapter contract tests with mocked transport. Swapping the adapter changes no caller code. |
| Q02 | F01 | Implement deterministic source checks on proposed claims. | Reject unknown IDs, citations outside selected versions or supplied context, and altered excerpts. |
| Q03 | Q02, Q01 | Implement claim-support verification and evidence-gap outcomes. | Reject a wrong unit and a wrong group on the right page. Preserve a supported claim in a partially answered question. |
| Q04 | Q03, R04, D04 | Connect the question API and worker to retrieval, generation, verification, and result persistence. | A seeded integration test returns a cited answer, an abstention, and a distinct provider error using the fake adapter. |
| Q05 | F04, D10 | Add document selection, question input, result states, and clickable citations. | UI tests cover partial answers, an empty selection, an unavailable provider, and keyboard activation of a citation. |
| Q06 | D08, D09, D11, Q04, Q05 | Package the local stack in Compose and exercise the first user journey. | From a clean database, Playwright uploads both sample papers, selects one, asks the latency question, opens page 4, and sees a gap for week 12. |

### Milestone 2 — Understand and export one paper

| ID | Needs | Deliverable | Test that closes the task |
| --- | --- | --- | --- |
| S01 | D07, Q03 | Summarize all readable sections in bounded batches and retain per-section coverage. | A paper with four readable sections and one unreadable section yields four cited section results and one explicit warning. |
| S02 | S01 | Produce an overall structured summary from verified section claims. | A conclusion found only in the last section appears with its original citation. No summary claim cites another summary as its source. |
| S03 | D07, Q03 | Extract objectives, methodologies, findings, and author-reported limitations into typed records. | A labeled fixture yields all reported fields. An omitted limitation is marked “not reported in readable text.” |
| S04 | D07, Q03 | Extract terms, concepts, and source-defined aliases. | A defined abbreviation links to its expansion and passage. An ambiguous abbreviation remains separate. |
| S05 | D07, Q03 | Extract statistics with metric, value, unit, population, and conditions when reported. | Two rows with equal values and different units retain their own contexts. A missing denominator stays unknown. |
| S06 | S02, S03, S04, S05, Q04 | Register summary and extraction job types and persist their typed results. | An API integration test submits each kind for one version and retrieves its verified records and coverage. |
| S07 | F04, D10 | Build a paper analysis view with section navigation, structured fields, and evidence links. | Fixture-backed UI tests locate a limitation, an unreported field, and a cited table cell. |
| S08 | F01, F03 | Implement a Markdown report renderer and download route for completed analyses. | A golden-file test checks question or scope, findings, gaps, filenames, physical pages, excerpts, and safe handling of Markdown characters. |
| S09 | Q06, S06, S07, S08 | Connect the paper view and report download. | From one uploaded paper, open a statistic's source and export a report containing the same value, unit, and page. |

### Milestone 3 — Compare a collection

| ID | Needs | Deliverable | Test that closes the task |
| --- | --- | --- | --- |
| C01 | S03, S05 | Align extracted findings by research question, population, metric, units, dataset, and conditions. | Classify fixture pairs as comparable, materially different, or missing context. Keep unknown values visible. |
| C02 | C01, Q03 | Produce a matrix of similarities and differences with evidence from each paper. | Compare three papers. Each populated cell cites the correct paper and a missing result stays empty with an explanation. |
| C03 | C01, Q03 | Identify apparent conflicts and explain their comparability. | Opposing findings under matched conditions cite both sides. Different populations or incompatible units produce a qualification. |
| C04 | S03, Q03 | Generate collection-scoped research-gap hypotheses from cited limitations and coverage. | A small sample can motivate a replication hypothesis. The output labels the inference and avoids claims about the entire literature. |
| C05 | C02, C03, C04, S06 | Register the comparison job and persist its matrix, conflicts, and hypotheses. | Reject a one-document request. A valid request preserves provenance and coverage for each selected document. |
| C06 | F04, D10 | Build the multi-select comparison view with evidence on both sides. | With mocked results, opening each side of a difference loads its own document and page. |
| C07 | C05, C06, S09 | Extend reports to comparisons and connect the full workflow. | Compare the sample papers through the UI, inspect both citations, and export a report with the same distinctions and hypotheses. |

### Milestone 4 — Explore relationships and run multi-step analysis

| ID | Needs | Deliverable | Test that closes the task |
| --- | --- | --- | --- |
| G01 | S04, Q03 | Extract typed, directed relationships between concepts and attach supporting claims. | A stated “method measures outcome” relation has evidence. Two terms appearing in the same paragraph alone create no edge. |
| G02 | G01, S06 | Persist graph nodes and edges, register the graph job, and filter its results by selected versions. | Merge source-defined aliases, preserve contradictory sourced relations, and exclude edges from an unselected paper. |
| G03 | F04, D10 | Add the Cytoscape.js graph view with a selectable relation and accessible list of edges. | Selecting the same edge on the graph or in the list reveals the same evidence and opens the expected page. |
| A01 | F01, Q01 | Define the investigation planner and validate its proposed steps against an allowed tool list. | A fake planner produces two valid subquestions. Reject out-of-scope version IDs and unsupported tool names before execution. |
| A02 | A01, R04, C05 | Implement scoped tools for retrieval, reading evidence, and comparing extracted records. | Each tool accepts explicit version IDs and returns typed evidence or a gap. A tool cannot expand the user's document selection. |
| A03 | A02, D03 | Execute plans with persisted checkpoints, call limits, and time limits. Count planning and verification calls toward the budget. | Kill a run after step two and resume without duplicating persisted results. Budget exhaustion stops further calls and preserves partial work. |
| A04 | A03, Q03, S06 | Synthesize verified claims from step results and register the investigation job. | A two-step question combines evidence from two papers. A missing premise yields a qualified result with the open subquestion. |
| A05 | F04, D10 | Add investigation progress and result views. | Fixture-driven UI shows completed steps, sources used, remaining gaps, and a budget-limited outcome. |
| A06 | G02, G03, A04, A05, C07 | Connect graph and investigation views and export their results. | An end-to-end test opens an edge citation and follows a multi-step finding to both sources. The exported report preserves those references. |

### Milestone 5 — Evaluate and hand over the release

| ID | Needs | Deliverable | Test that closes the task |
| --- | --- | --- | --- |
| E01 | F02 | Create a held-out evaluation set with answerable, partial, and unanswerable questions, plus conflict and gap examples. | Manually annotate expected evidence, acceptable answers, and expected gaps before running a model. Keep this set separate from development fixtures. |
| E02 | E01, Q04 | Implement an evaluation runner for retrieval, citation accuracy, claim support, and abstention. Record model, parser, and index revisions. | Intentionally supply a wrong page, a relevant page with an unsupported claim, and an omitted answer. They fail distinct metrics. |
| E03 | Q06, A04 | Exercise reliability and privacy across the full stack. | Test restart during a job, provider timeout, deletion during analysis, and instructions embedded in a PDF. Check logs for seeded secrets and excerpts. |
| E04 | E02, E03, A06 | Run the release evaluation and write the setup and recovery instructions. | A fresh local install completes the four milestone journeys. Record actual scores, reviewed failures, and the exact command and revisions used. |

## 5. Build order, verification, and handoff

**Where to start.** After approval, take F01 and F02 first. Backend setup, frontend setup, storage, parser work, and adapter work can then proceed against those contracts and fixtures. Q06 is the first usable release candidate for cited Q&A. Review that interaction before expanding to paper analysis. S09, C07, and A06 each give the researcher another complete workflow to try.

**Local setup contract.** The implementation should provide a Compose stack with an API serving the built frontend, a worker, and PostgreSQL. Bind the user-facing service to loopback. Persist PDF files, database data, and downloaded models across restarts. Include an example configuration with provider, model ID, data paths, upload limits, and worker budgets. Provision migrations and local model assets explicitly. A missing cloud credential should disable hosted generation with an actionable status while the library remains usable.

| Planned command | Intended outcome once its task lands |
| --- | --- |
| `docker compose up --build` | Start the local workspace after initial configuration and asset setup (Q06). |
| `pytest` | Run deterministic backend unit and integration tests against the isolated test database. |
| `npm test` in the frontend directory | Run fixture-backed component tests once and exit. |
| `npx playwright test` in the frontend directory | Exercise milestone journeys against a clean stack configured with the fake generation adapter. |
| `python -m docintel.evaluate --dataset tests/eval/heldout` | Produce a versioned evaluation report using the configured provider (E02). Run hosted evaluation explicitly, outside ordinary CI. |

**Proposed release targets.** Begin with at least 30 held-out questions, including at least 10 unanswerable questions. Score retrieval on answerable items, abstention on unanswerable items, and support on individual factual claims. Report numerators and denominators. Small samples are useful for finding failures but give imprecise estimates of performance on new papers.

| Check | Initial acceptance target |
| --- | --- |
| Retrieval | For at least 90% of answerable questions, the top five passages contain an annotated supporting passage. For multi-source questions, also report the fraction for which all required sources were retrieved. |
| Citation navigation | Every displayed citation in the fixture journeys opens the expected document version and physical page. |
| Factual support | A human reviewer judges at least 95% of sampled factual claims supported by their displayed evidence. Report numeric and table failures separately. |
| Appropriate abstention | At least 90% of unanswerable questions receive an explicit evidence gap. Report answer coverage on answerable questions alongside this score to expose excessive abstention. |
| Recovery and provider isolation | Restart and deletion tests pass. CI exercises a second adapter through the same contract. A separate configured live smoke test verifies a real hosted response before release. |

**Definition of done for a task.** Its stated acceptance test passes, touched interfaces match the shared contract, and the reviewer can reproduce the result from documented fixtures. A milestone closes when its final integration task passes. Keep task IDs in future issues and pull requests so the project owner can approve and review small increments.
