# AI Meeting & Lecture Summarizer (NotePulse AI)

A full-stack, security-hardened application that transforms lecture materials, meeting recordings, and documents into structured summaries, key points, action items, lecture notes, meeting minutes, review questions, and keywords.

Built strictly with **HTML5, CSS3, Vanilla JavaScript**, **Python FastAPI**, and **MongoDB** — with real external AI API integration (Google Gemini or OpenAI) and **zero fake summaries**.

---

## Features

- **Document & Audio Support:** Upload `.pdf`, `.docx`, `.txt`, `.mp3`, `.wav`, and `.m4a` files.
- **Drag-and-Drop Upload with Live Progress:** Real upload progress tracking via `XMLHttpRequest` plus extraction/transcription stage feedback.
- **Text Extraction:** Automatic PDF (`pypdf`), DOCX (`python-docx`, including tables), and TXT (multi-encoding) extraction.
- **Real Audio Transcription:** Transcribes MP3/WAV/M4A via **OpenAI Whisper** or **Google Gemini** multimodal API.
- **Structured AI Summarization:** Generates validated JSON containing:
  - Executive summary (`short` or `detailed`)
  - Key points
  - Action items (task, owner, due date, priority)
  - Structured lecture notes
  - Meeting minutes (agenda, decisions, discussion highlights)
  - Important review/follow-up questions
  - Keywords
- **Persistent History & Management:** All users, uploaded files, and summaries are stored in MongoDB with `ObjectId` references and search indexes.
- **Search & Filter:** Filter history by keyword, content type (`lecture`, `meeting`, `document`), and length (`short`, `detailed`).
- **Copy & Export:** Copy summary text to clipboard or download as **Markdown (`.md`)**, **Plain Text (`.txt`)**, or **JSON (`.json`)**.
- **Authentication & Isolation:** Account registration/login with `scrypt` password hashing, signed JWTs, and strict per-user data isolation.
- **Light & Dark Theme:** Persisted theme preference with responsive mobile/desktop layout.

---

## Repository Structure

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

---

## Prerequisites (Windows 11)

- **Python 3.11+** (tested on Python 3.14)
- **MongoDB Community Server** running locally on `mongodb://127.0.0.1:27017` (or a MongoDB Atlas URI)
- **AI API Key** (required for real summarization & audio transcription):
  - **Google Gemini:** https://aistudio.google.com/ (`GEMINI_API_KEY`)
  - **OpenAI:** https://platform.openai.com/ (`OPENAI_API_KEY`)

---

## Installation & Setup (Windows 11 PowerShell)

### 1. Open the project folder
```powershell
cd AI-Meeting-Lecture-Summarizer
```

### 2. Create and activate a virtual environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
*(If `python` points to the Microsoft Store alias, invoke your installed Python path directly, e.g. `C:\Users\<you>\AppData\Local\Programs\Python\Python314\python.exe -m venv .venv`.)*

### 3. Install backend dependencies
```powershell
pip install -r src\backend\requirements.txt
```

### 4. Configure environment variables
```powershell
Copy-Item .env.example .env
```
Edit `.env` and set:
- `JWT_SECRET_KEY` (generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"`)
- `MONGODB_URI` (default: `mongodb://127.0.0.1:27017`)
- `AI_PROVIDER` (`gemini` or `openai`)
- `GEMINI_API_KEY` or `OPENAI_API_KEY`

> **Important:** API keys are strictly server-side and are never exposed to the frontend. If no AI API key is set, `/api/summaries/generate` and audio uploads return HTTP `503` — fake summaries are never generated.

### 5. Start MongoDB (if not running as a service)
```powershell
net start MongoDB
```
*(Or run `mongod --dbpath C:\data\db` in a separate terminal.)*

### 6. Run the application
```powershell
cd src\backend
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

Open your browser at:
- **Web App:** http://127.0.0.1:8000
- **Interactive API Docs (Swagger):** http://127.0.0.1:8000/docs

## Container Deployment

The repository includes a production Docker image and Render blueprint:

```bash
docker build -t note-pulse-ai .
docker run --rm -p 8000:8000 \
  -e APP_ENV=production \
  -e JWT_SECRET_KEY="<long-random-secret>" \
  -e MONGODB_URI="<mongodb-atlas-or-managed-mongodb-uri>" \
  -e GEMINI_API_KEY="<api-key>" \
  note-pulse-ai
```

Set `MONGODB_URI`, `JWT_SECRET_KEY`, and `GEMINI_API_KEY` (or `OPENAI_API_KEY`) as
encrypted environment variables in the hosting platform. A Render deployment can use
`render.yaml`; it will still require the external MongoDB and AI values.

---

## REST API Reference

| Method | Endpoint | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | No | Service, MongoDB, and AI configuration status (no secrets). |
| `POST` | `/api/auth/register` | No | Register a new user account and return JWT. |
| `POST` | `/api/auth/login` | No | Authenticate user and return JWT. |
| `GET` | `/api/auth/me` | Yes | Return current authenticated user profile. |
| `POST` | `/api/files/upload` | Yes | Upload, validate, extract text or transcribe audio, store in MongoDB. |
| `GET` | `/api/files` | Yes | List current user's uploaded files. |
| `GET` | `/api/files/{file_id}` | Yes | Retrieve file metadata and full extracted text. |
| `DELETE` | `/api/files/{file_id}` | Yes | Delete file from disk and MongoDB (optional `?delete_summaries=true`). |
| `POST` | `/api/summaries/generate` | Yes | Generate real AI summary from `file_id`. |
| `GET` | `/api/summaries` | Yes | List, search (`?q=`), and filter (`?content_type=&summary_length=`) summaries. |
| `GET` | `/api/summaries/{summary_id}` | Yes | Fetch full structured summary document. |
| `GET` | `/api/summaries/{summary_id}/download?format=md\|txt\|json` | Yes | Download summary in chosen format. |
| `DELETE` | `/api/summaries/{summary_id}` | Yes | Delete summary owned by the current user. |

---

## Security Highlights

- Passwords hashed using stdlib **`scrypt`** with random per-user salt and constant-time verification.
- JWT (`HS256`) tokens with strict `exp` and `sub` validation.
- File uploads validated against allowlist extensions, magic-byte signatures, and streaming size limits (`MAX_FILE_SIZE_MB`).
- UUID-generated filenames stored inside `uploads/` with resolved path-traversal checks.
- Prompts delimit source content inside `<source_content>...</source_content>` to mitigate prompt injection.
- AI responses strictly validated against the Pydantic `AISummaryOutput` schema.
- Frontend builds DOM elements via `createElement`/`textContent` (no `innerHTML` with untrusted data).
- Security headers set on every HTTP response (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Content-Security-Policy`).

See [skills/security-review.md](skills/security-review.md) for the full audit checklist and [docs/architecture.md](docs/architecture.md) for system diagrams and database schemas.

---

## Testing & Verification

1. Verify backend health:
   ```powershell
   Invoke-RestMethod http://127.0.0.1:8000/api/health
   ```
2. Register an account via the UI (or `POST /api/auth/register`).
3. Upload a valid `.txt`, `.pdf`, or `.docx` file and confirm word count extraction.
4. Attempt uploading a disallowed file (e.g. `.exe` or disguised `.pdf`) and verify HTTP `415` rejection.
5. With no AI key configured, verify `/api/summaries/generate` returns HTTP `503` (confirming no fake summaries are produced).
6. Configure a real `GEMINI_API_KEY` or `OPENAI_API_KEY`, restart the server, and generate both `short` and `detailed` summaries.
7. Test History search, Content Type / Length filters, Copy, Download (`.md`, `.txt`, `.json`), and Delete.
