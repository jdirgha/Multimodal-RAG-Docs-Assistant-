# Multimodal Personal Document Assistant

Upload your personal documents — insurance policies, bank statements, tax
returns, ID cards, photographed receipts — and ask questions about them in
plain English. The assistant answers only from what is actually in your files.
When the documents don't contain the answer, it says so instead of guessing.

Parsing, chunking, embeddings, and reranking all run locally on your machine.
The only thing that leaves your computer is the text sent to the language model
that writes the final answer (Google Gemini or Anthropic Claude, your choice),
unless you explicitly turn on the optional LlamaParse fallback for parsing.

![Chat interface answering questions about an uploaded insurance policy](docs/screenshots/chat.png)

Two of those answers show the safety behavior. The coverage limits came back
below the confidence threshold, so the reply is hedged rather than stated
flatly. The group number is genuinely absent from the document, so the
assistant says so instead of inventing one.

## How it works

### Ingestion (when you upload a file)

Ingestion runs in two phases so a document becomes usable as fast as possible.

**Phase 1 — makes the document searchable, then marks it `ready`:**

1. **Parse.** For PDFs with a real embedded text layer, `pypdf` extracts the
   text in well under a second. Only scanned or image-only PDFs fall through to
   Docling's slower layout/table models. DOCX and other formats go straight to
   Docling. Images get a placeholder that OCR fills in next.
2. **OCR.** Uploaded images are read directly, and PDF pages that came back
   without usable text are rasterized first. Both go through PaddleOCR when it
   is installed, otherwise Tesseract.
3. **Chunk.** The parsed Markdown is split into roughly 500-token chunks with
   15 percent overlap, respecting page breaks and headings.
4. **Embed.** Chunks are embedded with `BAAI/bge-small-en-v1.5` and stored in
   ChromaDB alongside their page number and section path.

**Phase 2 — background enrichment, after the document is already queryable:**

5. **Classify** the document as `health_insurance`, `bank_statement`,
   `id_card`, `tax_return`, or `generic`. Keyword heuristics resolve most real
   documents instantly; the model is only asked when they can't tell.
6. **Extract structured fields** against a per-type schema (policy number,
   deductible, closing balance, tax year, and so on).
7. **Validate.** Every extracted value is checked against the text of its
   source page. Values that don't appear there are scored low, and a document
   with low-confidence fields is marked `needs_review`.

Enrichment only powers fast field lookups, type badges, and conflict detection.
Search already covers the same content, so if enrichment is slow or fails, the
document still works — it just loses the shortcuts.

### Answering a question

The chat endpoint runs a tool-calling agent rather than a fixed pipeline. The
agent sees the question and decides which tools to call:

| Tool | What it does |
| --- | --- |
| `search_documents` | Hybrid search over your chunks (see below) |
| `lookup_field` | Exact lookup of an already-extracted field, for questions that map cleanly to one |
| `get_document_overview` | Filename, type, and opening text of each document, for "what is this?" questions |

`search_documents` runs BM25 keyword search and dense vector search in
parallel, fuses the two rankings with Reciprocal Rank Fusion, and re-scores the
combined candidates with the `BAAI/bge-reranker-base` cross-encoder. Keyword
search catches exact strings like policy numbers and form codes; vector search
catches paraphrases. The fusion means you don't have to choose.

After the agent writes its answer:

1. Passages the answer didn't actually draw on are dropped, so a broad search
   across several documents doesn't attach unrelated sources to the result.
2. A verification pass checks each claim in the answer against the remaining
   source text.
3. A confidence score is computed from retrieval quality and whether
   verification passed. Below 0.55 the answer is prefixed with "I'm not fully
   certain, but here's what I found."
4. Markdown and any stray page markers are stripped, since the UI renders
   answers as plain text.

Answers stream to the browser over Server-Sent Events.

## Stack

| Layer | Choice |
| --- | --- |
| API | FastAPI |
| Database | SQLite via SQLModel, in WAL mode |
| Vector store | ChromaDB, embedded persistent mode by default |
| Parsing | pypdf fast path, Docling, optional LlamaParse |
| OCR | PaddleOCR if installed, otherwise Tesseract |
| Embeddings | `BAAI/bge-small-en-v1.5` (sentence-transformers) |
| Reranker | `BAAI/bge-reranker-base` cross-encoder |
| Keyword search | `rank-bm25` |
| Agent | LangChain `create_agent` (LangGraph based) |
| Language model | Gemini or Claude |
| Frontend | Next.js 14 App Router, TypeScript, Tailwind CSS, lucide-react |

The provider is chosen at runtime: Gemini if `GEMINI_API_KEY` is set, Claude if
only `ANTHROPIC_API_KEY` is set, or whichever you name in `LLM_PROVIDER`. The
Gemini client walks a list of fallback models when one hits a quota limit, since
the free tier meters requests separately per model.

Without any API key the backend still ingests, indexes, and searches documents.
Chat replies that it couldn't find the information, because there is no model
available to write an answer.

## Quick start

### 1. Environment

```bash
cp .env.example .env
cp backend/.env.example backend/.env
```

Get a free Gemini key at https://aistudio.google.com/apikey and put it in
`backend/.env`:

```
GEMINI_API_KEY=your-key-here
```

### 2. Backend

```bash
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Interactive API docs: http://localhost:8000/docs

The embedding and reranker weights download from Hugging Face on first use, so
the first start takes a while. They are then loaded in the background at
startup, which keeps the first question fast.

**OCR is a separate install.** Images and scanned PDFs are read with
`pytesseract`, which is a wrapper around the `tesseract` binary:

```bash
brew install tesseract            # macOS
# apt-get install tesseract-ocr   # Debian/Ubuntu
```

Without it, image uploads and scanned PDFs ingest with no text, and questions
about them return "not found in the provided documents."

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The frontend talks to `http://localhost:8000` by
default; override with `NEXT_PUBLIC_API_URL`.

### Docker Compose

```bash
export GEMINI_API_KEY=your-key-here
docker compose up --build
```

Frontend on port 3000, backend on port 8000. Chroma runs embedded inside the
backend container. `docker compose --profile remote-chroma up` also starts
Chroma as its own service on port 8001, though pointing the backend at it means
editing `USE_EMBEDDED_CHROMA` in `docker-compose.yml`, where it is currently
pinned to `true`.

Note that the backend image does not install `tesseract`, so OCR is unavailable
in Docker. Text-based PDFs, DOCX, and Markdown work normally.

## Configuration

Settings are read from `backend/.env` and the repository-root `.env`. Every
field below is an environment variable of the same name in uppercase.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | empty | Google AI Studio key |
| `ANTHROPIC_API_KEY` | empty | Anthropic key |
| `LLM_PROVIDER` | `auto` | `auto`, `gemini`, or `anthropic` |
| `ENABLE_LLAMAPARSE_FALLBACK` | `false` | Use LlamaParse when local parsing is poor |
| `LLAMAPARSE_API_KEY` | empty | Required if the above is enabled |
| `ENABLE_OCR` | `true` | Run OCR on scanned pages and images |
| `FAST_PDF_PARSE` | `true` | Skip Docling for PDFs with a good text layer |
| `WARM_MODELS_ON_STARTUP` | `true` | Preload embedding and reranker weights |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Chroma collections are namespaced per model, so changing this starts a fresh index |
| `RERANKER_MODEL` | `BAAI/bge-reranker-base` | Cross-encoder used for final ranking |
| `RETRIEVAL_TOP_K` | `15` | Candidates pulled from each retriever |
| `RERANK_TOP_K` | `5` | Passages kept after reranking |
| `CONFIDENCE_ABSTAIN_THRESHOLD` | `0.55` | Below this, the answer is hedged |
| `USE_EMBEDDED_CHROMA` | `true` | Embedded Chroma versus a remote server |
| `CORS_ORIGINS` | localhost:3000 | Comma-separated or JSON list |

## API

| Method | Path | Notes |
| --- | --- | --- |
| POST | `/documents/upload` | multipart `file`, returns 202 with `{ document_id, status }` |
| GET | `/documents` | All documents, newest first |
| GET | `/documents/{id}/status` | Poll until `ready`, `needs_review`, or `failed` |
| GET | `/documents/{id}/fields` | Extracted fields with page and confidence |
| GET | `/documents/{id}/file` | The original file, for inline preview |
| GET | `/documents/conflicts/list` | Documents that may be competing versions |
| DELETE | `/documents/{id}` | Removes rows, vectors, and files from disk |
| POST | `/chat` | SSE stream, see below |
| GET | `/chat/sessions` | Conversation list for the sidebar |
| GET | `/chat/{session_id}/history` | Messages in one conversation |
| DELETE | `/chat/sessions/{session_id}` | Delete a conversation |
| GET | `/health` | Which provider is active and which features are on |

`POST /chat` takes `{ session_id, message, document_ids? }`. Omit
`document_ids` to search everything. It emits four SSE event types:

- `token` — a piece of the answer, append it
- `replace` — the full answer was rewritten, replace what you have
- `final` — `{ citations, confidence, verified }`
- `done` — the stream is complete

`citations` carries chunk id, document id, page number, and section path for
the passages the answer was grounded in. The API returns them and they are
stored with the message, but the current UI does not display them.

## Reliability behavior

- Extracted values are checked against their source page before being trusted.
- Every answer goes through a claim-versus-source verification pass.
- Low-confidence answers are prefixed with a hedge; answers that already say
  nothing was found are left alone, since hedging a refusal reads as
  self-contradictory.
- Hitting the free-tier rate limit produces an explicit message about the quota,
  never a false "not found."
- Re-uploading identical content returns the existing document instead of
  creating a duplicate.
- Two documents of the same type are only flagged as conflicting versions when
  they share an identifying field (policy number, account number, taxpayer name)
  and their effective dates differ or are missing. A banner then asks which one
  is current.
- Documents stuck in `processing` after a crash are re-queued at startup.

## Interface

- `/chat/[sessionId]` is the main screen: a message thread, scope chips to
  limit questions to specific documents, and drag-and-drop upload anywhere on
  the page. Uploads wait for ingestion to finish before the document becomes
  selectable.
- The sidebar lists past conversations and collapses into a drawer on mobile.
- `/documents` is the library: upload zone, per-document status and type
  badges, an inline preview modal for PDFs and images, and delete.

![Document library with the upload area and the list of stored documents](docs/screenshots/documents.png)

## Evaluation

Ten questions in `backend/tests/eval_set/questions.json` cover direct field
lookups, an open-ended coverage question, a table spanning a page break, noisy
OCR-style text, two conflicting policies, and one question whose answer is
deliberately absent so abstention can be tested. Fixtures are Markdown files in
`backend/tests/eval_set/fixtures/`.

```bash
cd backend
source .venv/bin/activate

# Runs the real agent used by /chat, in a throwaway database. Needs an API key.
python -m tests.eval_set.run_agent_eval

# Faster checks that don't require an API key: an end-to-end smoke test over
# the older pipeline, conflict detection, and question-schema validation.
pytest tests/eval_set/test_eval.py -q

# Older non-agent pipeline, with optional Ragas metrics.
python -m tests.eval_set.run_eval --ragas
```

`run_agent_eval` writes `agent_eval_results.json` with the answer to every
question. The committed run scored 9 out of 10; results vary between runs
because they depend on the language model.

## Project layout

```
backend/app/
  agent/       tool-calling agent and the tools it can use
  api/         FastAPI routes for documents and chat
  ingestion/   parse, OCR, chunk, classify, extract
  retrieval/   embeddings, vector store, BM25, hybrid fusion, reranking
  generation/  provider-agnostic model client, prompts, verification
  schemas/     per-document-type field schemas and API models
  db/          SQLModel tables and session handling
  utils/       confidence scoring and abstention rules
frontend/src/
  app/         routes: /chat/[sessionId] and /documents
  components/  chat panel, sidebar, upload zone, document cards, preview modal
  lib/         API client and shared types
```

## Limitations

- Single local user. There is no authentication and no multi-user separation.
- Everything is stored unencrypted under `backend/data/`.
- OCR quality on photographed documents depends entirely on Tesseract.
- Citations are computed and returned by the API but not shown in the UI.
- Answers render as plain text, so tables in a reply lose their structure.

## License

MIT. See [LICENSE](LICENSE).
