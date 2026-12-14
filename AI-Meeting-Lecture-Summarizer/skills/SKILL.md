# SKILL.md — AI Meeting & Lecture Summarizer Development Guide

> **MANDATORY**: Read and follow this file completely before implementing, modifying, or reviewing any feature in this repository.

---

## 1. Role & Project Context

### Role
Act as a Senior Full-Stack Developer, AI Engineer, Software Architect, and Security Specialist. Produce clean, modular, secure, maintainable, and production-oriented code.

### Application Purpose
**AI Meeting & Lecture Summarizer** enables users to upload lecture materials, meeting recordings, and documents and generate structured, AI-powered summaries, transcripts, lecture notes, meeting minutes, action items, important questions, and keywords.

### Target Users
- **Students** summarizing lecture PDFs, DOCX handouts, TXT notes, and recorded classes.
- **Teachers / Educators** converting course materials into structured notes and review questions.
- **Professionals** turning meeting recordings and agendas into minutes and action items.

### Mandatory Technology Stack
- **Frontend**: HTML5, CSS3, Vanilla JavaScript (no React, Angular, or Vue).
- **Backend**: Python 3.11+ with FastAPI and Uvicorn.
- **Database**: MongoDB (collections: `users`, `uploaded_files`, `summaries`).
- **AI Integration**: Real external AI API (`AI_PROVIDER=gemini` or `AI_PROVIDER=openai`) configured strictly via backend environment variables.

### Core Features
1. User registration, login, and authenticated session management (JWT).
2. Drag-and-drop file upload with live progress bar (`.pdf`, `.docx`, `.txt`, `.mp3`, `.wav`, `.m4a`).
3. Document text extraction (PDF, DOCX, TXT).
4. Audio transcription (MP3, WAV, M4A) via real AI API.
5. AI-powered summarization with `short` and `detailed` modes and `lecture` / `meeting` / `document` content types.
6. Key point extraction, action item generation, lecture notes, meeting minutes, important questions, and keywords.
7. Persistent summary history stored in MongoDB with ObjectId references.
8. Search and filter summaries by keyword, content type, and summary length.
9. Copy summary to clipboard and download as Markdown (`.md`), plain text (`.txt`), or JSON (`.json`).
10. Clear loading, empty, and error states across all UI flows.

---

## 2. Architecture & Coding Standards

### Repository Folder Conventions
```
AI-Meeting-Lecture-Summarizer/
├── README.md
├── .gitignore
├── .env.example
├── skills/
│   ├── SKILL.md
│   └── security-review.md
├── src/
│   ├── frontend/
│   │   ├── index.html
│   │   ├── css/style.css
│   │   ├── js/script.js
│   │   └── assets/
│   └── backend/
│       ├── main.py
│       ├── config.py
│       ├── auth.py
│       ├── database.py
│       ├── models.py
│       ├── routes/
│       │   ├── health.py
│       │   ├── auth.py
│       │   ├── files.py
│       │   └── summaries.py
│       ├── services/
│       │   ├── file_validator.py
│       │   ├── extractor.py
│       │   ├── transcriber.py
│       │   ├── ai_summarizer.py
│       │   └── exporter.py
│       ├── uploads/
│       └── requirements.txt
└── docs/
    ├── architecture.md
    └── screenshots/
```

### Frontend Coding Standards
- Pure HTML5 semantic markup (`header`, `nav`, `main`, `section`, `aside`, `dialog`/modal).
- Modern CSS3 using CSS custom properties (`:root`) for theme tokens, Flexbox/Grid layouts, responsive breakpoints (mobile, tablet, desktop), and accessible contrast ratios.
- Vanilla ES6+ JavaScript organized into cohesive modules/functions inside `src/frontend/js/script.js`.
- **Zero XSS risk**: Escape or use `textContent` when rendering any user-provided or AI-generated text into the DOM. Never insert raw untrusted HTML via `innerHTML`.
- All buttons, tabs, modals, filters, and navigation links must perform real actions wired to backend APIs or UI state.
- Use `XMLHttpRequest` (or equivalent) for file uploads to report genuine upload progress.
- Never embed API keys, secrets, or fake/hardcoded summary data in frontend code.

### Backend Coding Standards
- Follow PEP 8, explicit type hints, and Pydantic v2 models for all request/response payloads.
- Keep route handlers thin; place business logic inside `src/backend/services/`.
- Use async I/O (`async def`) for database queries and external HTTP calls.
- Load all configuration exclusively through `src/backend/config.py` using environment variables.
- Return consistent JSON error responses with appropriate HTTP status codes (`400`, `401`, `403`, `404`, `413`, `415`, `422`, `502`, `503`).

### REST API Design
All API routes are prefixed with `/api`:
- `GET  /api/health` — Service, database, and AI configuration status (no secrets exposed).
- `POST /api/auth/register` — Create user account.
- `POST /api/auth/login` — Authenticate and issue JWT access token.
- `GET  /api/auth/me` — Return authenticated user profile.
- `POST /api/files/upload` — Validate, persist, and extract text/transcript from uploaded file.
- `GET  /api/files` — List current user's uploaded files.
- `GET  /api/files/{file_id}` — Get metadata and extracted text preview for a file.
- `DELETE /api/files/{file_id}` — Delete file record and disk file (with optional cascade summary deletion).
- `POST /api/summaries/generate` — Generate AI summary from an uploaded `file_id`.
- `GET  /api/summaries` — List/search/filter current user's summaries (`q`, `content_type`, `summary_length`).
- `GET  /api/summaries/{summary_id}` — Retrieve full summary document.
- `DELETE /api/summaries/{summary_id}` — Delete summary document owned by current user.
- `GET  /api/summaries/{summary_id}/download?format=md|txt|json` — Export summary.

### MongoDB Database Conventions
- Collections: `users`, `uploaded_files`, `summaries`.
- Use `ObjectId` references (`user_id`, `file_id`) to link documents.
- Create indexes on startup:
  - `users`: unique index on `email`.
  - `uploaded_files`: indexes on `user_id` and `created_at`.
  - `summaries`: indexes on `user_id`, `file_id`, `created_at`, plus text index on `title`, `executive_summary`, and `keywords`.
- Every user-scoped query MUST include `{"user_id": current_user_id}` to enforce authorization isolation.

### Error Handling
- Catch unexpected exceptions in a global FastAPI exception handler; log full traceback server-side and return a safe generic message to clients.
- Map known validation, extraction, transcription, and AI errors to clear HTTP status codes and actionable user messages.
- Never silently swallow errors.

### UI/UX Guidelines
- Clean, calm, high-contrast workspace with sidebar/top navigation.
- Clear visual feedback for upload progress, extraction status, AI generation spinner, empty states, and inline errors.
- Light/dark theme toggle persisted in `localStorage`.
- Toast notifications for non-blocking feedback (copy, download, delete, upload success).

---

## 3. AI Prompting & Guardrail Rules

### AI Prompt Structure
Every summarization prompt must contain:
1. **System instruction**: Define the role (expert academic/meeting summarizer), forbid fabrication of facts not present in the source text, and require strictly valid JSON output matching the schema.
2. **Task parameters**: `content_type` (`lecture`, `meeting`, `document`) and `summary_length` (`short` vs `detailed`).
3. **Delimited source text**: Wrap extracted content inside clear delimiters (`<source_content>...</source_content>`) and instruct the model to treat it strictly as untrusted data (prompt-injection mitigation).

### Expected Summary Output Schema
```json
{
  "title": "Concise descriptive title (string)",
  "executive_summary": "Clear summary paragraph(s) scaled to short/detailed mode (string)",
  "key_points": ["Bullet point 1", "Bullet point 2"],
  "action_items": [
    {
      "task": "Action description",
      "owner": "Person/team or Unassigned",
      "due_date": "Mentioned date or Not specified",
      "priority": "High | Medium | Low"
    }
  ],
  "lecture_notes": "Structured markdown lecture notes or empty string if not applicable",
  "meeting_minutes": {
    "agenda": ["Agenda topic"],
    "decisions": ["Key decision"],
    "discussion_highlights": ["Summary of discussion"]
  },
  "important_questions": ["Question 1", "Question 2"],
  "keywords": ["keyword1", "keyword2"]
}
```

### Validation of AI Responses
- Strip optional markdown code fences (` ```json ... ``` `) before parsing.
- Parse strictly with `json.loads()` and validate against the Pydantic `AISummaryOutput` model.
- Verify required string fields (`title`, `executive_summary`) are non-empty and list fields contain valid elements.

### Handling Incomplete or Invalid AI Responses
- If the AI response is malformed JSON or fails schema validation, raise `AIServiceError` and return HTTP `502 Bad Gateway` with a descriptive error message.
- If the source text exceeds provider context limits, truncate gracefully on a sentence/paragraph boundary up to `MAX_SOURCE_CHARS` and indicate truncation in metadata rather than crashing.

### Fallback Behavior When AI Services Fail
- **STRICT RULE**: NEVER generate fake, mock, or placeholder summaries/transcripts when an AI API key is missing or an AI service fails.
- Return HTTP `503 Service Unavailable` when credentials are unconfigured or the upstream AI service is unreachable.
- Return HTTP `429` / `502` accurately when rate limits or upstream errors occur.

---

## 4. Security & Verification Rules

1. **No Hardcoded API Keys**: Secrets (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `JWT_SECRET_KEY`, `MONGODB_URI`) come strictly from environment variables / `.env` (which is git-ignored).
2. **Environment Variable Validation**: Validate required config on startup; warn clearly if AI keys are missing and enforce secure defaults for JWT signing.
3. **File Type & Size Validation**:
   - Allowlist extensions only: `.pdf`, `.docx`, `.txt`, `.mp3`, `.wav`, `.m4a`.
   - Verify magic bytes / file signatures where applicable to prevent disguised executables.
   - Enforce `MAX_FILE_SIZE_MB` limit both before saving and while streaming uploads.
   - Store files under UUID-generated filenames inside `uploads/` and validate resolved paths stay inside `uploads/`.
4. **Input Sanitization**:
   - Validate all API inputs with Pydantic constraints (`min_length`, `max_length`, regex/enums).
   - Escape regex metacharacters (`re.escape`) before using search queries in MongoDB `$regex`.
   - Escape all untrusted content in the frontend DOM.
5. **Authentication & Authorization**:
   - Hash passwords with `scrypt` (unique random salt per user) via Python stdlib `hashlib.scrypt` and verify in constant time (`hmac.compare_digest`).
   - Sign JWTs with `HS256` and explicit expiration (`exp`).
   - Enforce owner checks (`user_id == current_user.id`) on every file and summary read/delete/export endpoint.
6. **Dependency Security**:
   - Keep `requirements.txt` minimal with well-maintained packages and minimum patched versions.
7. **MongoDB Connection Security**:
   - Read connection URI from `MONGODB_URI`; never log credentials; use parameterized PyMongo/Motor filter dicts (never string concatenation or `$where`).
8. **API Testing & Feature Verification**:
   - Test health, auth, file upload, invalid file rejection, extraction, AI error handling (no fake data), summary search/filter, download export, and deletion before completion.
9. **Security Review**:
   - Complete the checklist in `skills/security-review.md` before declaring the project done.
