# Geological Knowledge Base and Project Memory

Stage 6 adds authenticated document ingestion and persistent project memory. See `/docs` in a running API instance for complete OpenAPI contracts.

## Document ingestion

Supported source files are PDF, DOCX, UTF-8 TXT, UTF-8 CSV, and Markdown (`.md`). Uploads use the same `MAX_UPLOAD_SIZE_MB` bound as dataset uploads. Original files are retained under `UPLOAD_DIR/knowledge/{project_id}/{document_id}/` and can be downloaded while the document exists. File paths are generated server-side and are never returned by the API.

The application extracts PDF page text (and preserves 1-based PDF page numbers), DOCX paragraphs and table rows, plain text, Markdown text, or CSV header/value rows. PDF OCR is not performed; scanned pages without an embedded text layer fail with a clear no-searchable-text error. DOCX packages are checked for encrypted members, excessive members, and expanded size. Extracted text is capped at 10 million characters and each document at 10,000 chunks. Text is split into bounded 1,800-character passages with 200-character overlap. Empty or malformed inputs enter an `error` state; the original remains available and the API exposes `processing_error` metadata.

Every chunk is stored in `document_chunks`, including content, page, stable chunk ID, and a normalized sparse 512-dimensional feature-hash vector. Embeddings are deterministic and local (BLAKE2b token hashing); retrieval computes cosine similarity over persisted vectors and never returns zero-score passages. This is a lightweight lexical retrieval method, not a transformer embedding model or a ChromaDB collection. It has no model download or external service dependency. Similar concepts expressed with unrelated vocabulary may not match; users can improve results with domain terms and synonyms. A future semantic model can replace the embedding function without changing the document or citation contracts.

Search results are citations constructed from actual indexed chunks and include document name, page where available, passage, chunk ID, source metadata, and relevance score. The search API does not generate or invent citations. Saved workflow citations prevent deleting the referenced document so provenance remains intact.

## Project memory

Memory records are project-scoped and include a category (`objective`, `finding`, `assumption`, `decision`, `risk`, `issue`, `scenario`, or `geological_observation`), key, value, source, optional agent type, and creation time. When a source is omitted, the API records the creating user ID as provenance. Project owners and editors can create, edit, and delete memories; project viewers can read and search. Relevant-memory search uses the same deterministic local feature-hash scoring and never crosses project boundaries.

Workflow agents automatically retrieve up to eight relevant memories from their workflow's project. The records are available to agent execution context and are returned in the persisted agent execution's `memory_context`; LLM interpretation receives this context under a separate project-memory label. Memory text remains context and is not treated as measured geological evidence or a calculated result.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| `POST`, `GET` | `/api/v1/projects/{project_id}/knowledge/documents` | Upload or list project documents |
| `GET`, `DELETE` | `/api/v1/knowledge/documents/{document_id}` | Read state or delete a document |
| `GET` | `/api/v1/knowledge/documents/{document_id}/original` | Download original source file |
| `POST` | `/api/v1/projects/{project_id}/knowledge/search` | Retrieve citation-grounded passages |
| `POST`, `GET` | `/api/v1/projects/{project_id}/memories` | Create or list project memories |
| `GET` | `/api/v1/projects/{project_id}/memories/relevant` | Retrieve relevant project memories |
| `GET`, `PATCH`, `DELETE` | `/api/v1/memories/{memory_id}` | Read, edit, or delete a memory |

Document states are `processing`, `indexed`, or `error`. Startup resumes documents left in `processing`; graceful shutdown waits for active indexing tasks. Documents with saved citations cannot be deleted. The Alembic migration `91a2e5c4f6b8` widens the memory category column to accommodate `geological_observation` and is reversible when no longer categories exist.

## Verification

Run backend tests from `backend/` with `python -m pytest -q`. Stage 6 tests cover PDF/DOCX/TXT/CSV/Markdown extraction, page provenance, bounded chunking, persistence, citation results, original-file retention, failure state, cross-project access, memory CRUD/retrieval, agent memory context, and indexing recovery.
