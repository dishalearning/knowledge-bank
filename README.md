<div align="center">

# 📚 Knowledge Bank

**AI textbook PDF digitization (Markdown, LaTeX, cropped S3 figures), bulk chapter-grounded question generation, and test-paper PDF export built on FastAPI, PostgreSQL, and Gemini.**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165%2B-009688?logo=fastapi&logoColor=white)](main.py)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-SQLAlchemy%20Async-4169E1?logo=postgresql&logoColor=white)](app/db.py)
[![Gemini](https://img.shields.io/badge/Google%20Gemini-3.5%20Flash--Lite-4285F4?logo=googlegemini&logoColor=white)](app/config.py)
[![S3 Storage](https://img.shields.io/badge/Storage-S3%20%2F%20WeasyPrint-FF9900?logo=amazons3&logoColor=white)](app/services/s3_service.py)
[![License: PolyForm Noncommercial](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0-6B7280)](LICENSE)

[What It Does](#-what-it-does) · [Architecture](#-architecture) · [Quick Start](#-quick-start) · [API Reference](#-api-reference) · [Evals & Tests](#-development--evals)

</div>

---

## 🎯 What It Does

Knowledge Bank uploads textbook PDFs, runs a two-pass Gemini Table of Contents extraction followed by batched 10-page AI chapter parsing, refines figure bounding boxes with PyMuPDF geometry, uploads cropped diagram PNGs to S3, and persists chapter Markdown + LaTeX + token counts in PostgreSQL. From any saved chapter, a structured LangChain + Gemini agent generates `mcq`, `short_answer`, and `long_answer` questions across `easy`, `medium`, and `hard` difficulties using the chapter's exact equations and embedded figures. FastAPI also exports selected questions to printable A4 PDFs via WeasyPrint and serves a zero-build frontend at `/`.

> [!IMPORTANT]
> - **Seven env vars are required at boot:** [`app/config.py`](app/config.py) has defaults only for `GEMINI_MODEL` (`gemini-3.5-flash-lite`); `GEMINI_API_KEY`, `DATABASE_URL`, and all five S3 variables must be set in `.env`.
> - **Database schema & migrations:** [`main.py`](main.py) runs `Base.metadata.create_all` at startup (creates missing tables, does not alter existing columns); `alembic` is listed in `pyproject.toml`, though no `alembic/` migrations exist yet.
> - **Unsigned image URLs vs. signed PDFs:** [`upload_image_and_get_url()`](app/services/s3_service.py) stores unsigned URLs (`{AWS_ENDPOINT_URL_S3}/{BUCKET_NAME}/chapters/images/<uuid>.png`) in chapter/question Markdown, so public `GetObject` read access is required on that prefix; exported test PDFs use 1-hour presigned URLs.

## ✨ Features

| Feature | Implementation |
|---|---|
| 📄 **Two-Pass AI PDF Parsing** | Detects TOC in pages 1–20 (full-PDF fallback), parses chapters in concurrent 10-page chunks with `pdf_chapter.md`, and logs per-chunk/chapter/book Gemini token usage. |
| 🖼️ **PyMuPDF Figure Cropping** | Refines Gemini `0..1000` `bbox_2d` boxes using vector drawings, raster bounds, and edge-text guards (`200` DPI PNG), expanding `[[FIGURE:<id>]]` at most once per figure. |
| 🧮 **LaTeX Recovery & Rendering** | Repairs JSON control-character slips (`\frac`, `\times`, `\nu`, `\lambda`, etc.) in [`text_utils.py`](app/services/text_utils.py) and renders Markdown + KaTeX + `DOMPurify` in [`app.js`](static/app.js). |
| 🧠 **Bulk Question Generation** | Generates structured `QuestionSet` items grounded strictly in `<chapter>` with verbatim embedded `![caption](url)` figures and balanced LaTeX. |
| 📑 **Test Paper PDF Export** | Renders selected questions and optional answer keys via [`test_template.html`](test_template.html) + WeasyPrint and returns a 1-hour presigned S3 PDF URL. |
| 🧪 **AI Eval Suite** | Benchmarks TOC detection, chapter recall, LaTeX, duplicate figures, figure bbox IoU/edge bleed, question generation, and LLM-as-a-Judge quality ([`evals/`](evals)). |

## 🏗 Architecture

```mermaid
flowchart LR
    UI["Web UI or API Client"] -->|GET / and /static| Static["StaticFiles"]
    UI -->|POST /books/ingest| Books["books_service"]
    UI -->|GET /chapters/| Chapters["chapters_service"]
    UI -->|POST /questions/generate| Questions["questions_service"]
    UI -->|POST /questions/export-pdf| Export["pdf_generator"]

    Books --> Parser["pdf_parser & text_utils"]
    Parser -->|TOC & 10p chunks| Gemini["Google GenAI SDK"]
    Parser -->|200 DPI PNGs| S3["S3 Storage"]
    Books --> DB[("PostgreSQL")]
    Chapters --> DB
    Questions --> Chapters
    Questions --> Agent["chat_agent (Gemini)"]
    Questions --> DB
    Export -->|WeasyPrint A4 PDF| S3
```

| Layer | Module | Responsibility |
|---|---|---|
| Entry & Static | [`main.py`](main.py) | Lifespan `create_all`, `no-store` headers on `/` and `/static/*`, routers, serves [`static/index.html`](static/index.html). |
| Routers & Schemas | [`app/routers/`](app/routers), [`app/schemas.py`](app/schemas.py) | `/books`, `/chapters`, `/questions` endpoints wrapped in `GlobalResponse[T]` with `TokenUsage`. |
| Services | [`app/services/`](app/services) | Two-pass PDF + figure extraction, LaTeX repair, question generation, S3 uploads, WeasyPrint PDF export. |
| Prompts & Constants | [`app/prompts/`](app/prompts), [`app/regexes.py`](app/regexes.py), [`app/enums.py`](app/enums.py) | `pdf_toc.md`, `pdf_chapter.md`, `tutor.md`, centralized regex constants, and enums. |
| Persistence | [`app/db.py`](app/db.py), [`app/models.py`](app/models.py) | Async SQLAlchemy engine (`pool_pre_ping=True`) and `Book`, `Chapter`, `Question` ORM models. |

## 🚀 Quick Start

### 1. Prerequisites

- **Python 3.12+** ([`.python-version`](.python-version): `3.12`) and **`uv`**
- **PostgreSQL** reachable over `psycopg` async (`postgresql+psycopg://...`)
- **Google Gemini API key** and an **S3-compatible bucket** (with GTK/Pango system libs installed if running WeasyPrint PDF export locally)

### 2. Environment

Create `.env` in the repository root. Every variable below except `GEMINI_MODEL` is required in [`app/config.py`](app/config.py):

```env
GEMINI_API_KEY=your_google_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/knowledge_bank
AWS_ENDPOINT_URL_S3=https://your-s3-endpoint.example.com
AWS_ACCESS_KEY_ID=your_access_key_id
AWS_SECRET_ACCESS_KEY=your_secret_access_key
AWS_REGION=ap-southeast-1
BUCKET_NAME=uploads
```

### 3. Install & Run

```powershell
# Install dependencies into .venv
uv sync

# Start FastAPI dev server on default port 8000
uv run fastapi dev main.py
```

Open **`http://127.0.0.1:8000/`** for the web UI, **`http://127.0.0.1:8000/docs`** for Swagger UI, or import [`apis/knowledge-bank.postman_collection.json`](apis/knowledge-bank.postman_collection.json) into Postman.

### 4. Verify It Works

```bash
curl --location "http://127.0.0.1:8000/books/?page=1&size=10"
```

Expected response (`GlobalResponse`):

```json
{"success":true,"data":[],"error":null,"trace_id":null}
```

## 📡 API Reference

All endpoints wrap responses in `GlobalResponse[T]` (`success`, `data`, `error`, `trace_id`). Full collection: [`apis/knowledge-bank.postman_collection.json`](apis/knowledge-bank.postman_collection.json).

<details open>
<summary><strong>Questions — <code>/questions</code></strong></summary>

| Method | Path | Request | Response `data` |
|---|---|---|---|
| `GET` | `/questions/` | Query: `page` (`1`), `size` (`20`), `chapter_id`, `book_id`, `difficulty` (`easy`\|`medium`\|`hard`), `type` (`mcq`\|`short_answer`\|`long_answer`) | `list[QuestionOut]` (`id`, `chapter_id`, `difficulty`, `type`, `question`, `answer`) |
| `POST` | `/questions/generate` | JSON `GenerateQuestionsRequest`: `chapter_id` (`int`) | `GenerateQuestionsResponse` (`questions`, `input_tokens`, `output_tokens`, `cached_tokens`, `total_tokens`, `response_time_ms`) |
| `POST` | `/questions/export-pdf` | JSON `GenerateTestPdfRequest`: `title`, `grade`, `subject`, `show_answers` (`true`), `questions` | `str` (1-hour presigned S3 PDF URL) |

</details>

<details>
<summary><strong>Books — <code>/books</code></strong></summary>

| Method | Path | Request | Response `data` |
|---|---|---|---|
| `GET` | `/books/` | Query: `page` (`1`), `size` (`10`), `subject`, `grade` | `list[BookOut]` (`id`, `name`, `subject`, `grade`, `input_tokens`, `output_tokens`, `cached_tokens`, `total_tokens`) |
| `POST` | `/books/ingest` | Multipart form: `file` (PDF), `name`, optional `subject`, `grade` | `IngestBookResponse` (`book_id`, `toc`, `toc_usage`, `chapters`, token totals, `response_time_ms`) |

</details>

<details>
<summary><strong>Chapters &amp; UI — <code>/chapters</code> &amp; <code>/</code></strong></summary>

| Method | Path | Request | Response `data` / Output |
|---|---|---|---|
| `GET` | `/chapters/` | Query: `book_id` (`int \| None`) | `list[ChapterOut]` (`id`, `name`, `input_tokens`, `output_tokens`, `cached_tokens`, `total_tokens`) |
| `GET` | `/chapters/content/{chapter_id}` | Path: `chapter_id` (`int`) | `str` (chapter Markdown + LaTeX + figure URLs) |
| `GET` | `/` | — | Serves [`static/index.html`](static/index.html) |

</details>

## 🧰 Tech Stack

| Component | Technologies |
|---|---|
| Web & Settings | FastAPI (`>=0.165.0`), Uvicorn (`>=0.54.0`), Pydantic Settings (`>=2.16.3`) |
| Database | PostgreSQL, SQLAlchemy Async (`>=2.1.9`), `psycopg[binary]` (`>=3.3.9`) |
| PDF & Storage | PyMuPDF (`>=2.2`), `pymupdf-layout`, `pymupdf4llm`, `boto3` (`>=1.44.23`), WeasyPrint (`>=70.0`), Jinja2 |
| AI | `google-genai` (`>=3.6.1`), LangChain (`>=1.5.2`), `langchain-google-genai` (`>=4.5.3`) |
| Frontend | HTML/CSS/JS ([`static/`](static)), `marked@15.0.7`, `DOMPurify@3.2.4`, `KaTeX@0.16.11` |

## 🔧 Development & Evals

```powershell
# Run all unit, API route, frontend runtime, and deterministic eval harness tests (60 tests)
uv run python -m unittest discover -s tests -q

# Run live Gemini AI evals (uses GEMINI_API_KEY; writes outputs to evals/reports/)
uv run python -m evals.run --suite all --fixture all
uv run python -m evals.run --suite chapter --fixture ncert --no-judge

# Check frontend JavaScript syntax (requires Node.js)
node --check static/app.js
```

## 📜 License

Copyright 2026 Disha Learning. Licensed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)** (`PolyForm-Noncommercial-1.0.0`) — non-commercial study and personal use permitted; commercial use requires written permission from Disha Learning.
