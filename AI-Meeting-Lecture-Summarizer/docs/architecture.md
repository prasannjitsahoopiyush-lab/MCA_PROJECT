# Architecture — AI Meeting & Lecture Summarizer

## System Overview

The application follows a clean three-tier architecture served from a single FastAPI entrypoint for streamlined local development on Windows 11.

```mermaid
flowchart LR
    User["Browser (HTML5 / CSS3 / Vanilla JS)"] -->|REST + JWT + XHR Upload| API["FastAPI Backend"]
    API --> Validator["File Validator (Allowlist + Magic Bytes + Size Cap)"]
    Validator --> Extractor["Text Extractor (PDF / DOCX / TXT)"]
    Validator --> Transcriber["Audio Transcriber (Whisper / Gemini)"]
    Extractor --> DB[("MongoDB: users, uploaded_files, summaries")]
    Transcriber --> DB
    API --> Summarizer["AI Summarizer (Gemini / OpenAI)"]
    Summarizer -->|Strict Pydantic Schema| DB
    API --> Exporter["Exporter (MD / TXT / JSON)"]
```

## Request Lifecycle

### 1. Authentication Flow
- `POST /api/auth/register` validates input via Pydantic, hashes the password with `scrypt` + random 16-byte salt, inserts into `users`, and returns a signed HS256 JWT.
- `POST /api/auth/login` verifies the password using `hmac.compare_digest` and returns a JWT.
- Protected endpoints validate the `Authorization: Bearer <token>` header via `get_current_user` and scope all database queries by `user_id`.

### 2. Upload & Extraction Flow
1. Frontend streams the selected file via `XMLHttpRequest` to `POST /api/files/upload` with real-time progress events.
2. `file_validator.py` verifies:
   - Extension is in `{.pdf, .docx, .txt, .mp3, .wav, .m4a}`.
   - First bytes match expected file magic signatures.
   - Streaming byte count stays within `MAX_FILE_SIZE_MB`.
   - Storage filename is a random UUID confined inside `UPLOAD_DIR`.
3. Document files go to `extractor.py`; audio files go to `transcriber.py`.
4. If extraction or transcription fails, the temporary file on disk is deleted before returning the HTTP error.
5. Extracted text and metadata are persisted to MongoDB `uploaded_files`.

### 3. AI Summarization Flow
1. `POST /api/summaries/generate` loads the user-owned `uploaded_files` document.
2. `ai_summarizer.py` checks that the active `AI_PROVIDER` (`gemini` or `openai`) has a valid API key. If missing, it raises HTTP `503` — **no fake summaries are ever returned**.
3. Source text is truncated cleanly on a paragraph/sentence boundary if exceeding `MAX_SOURCE_CHARS`, then wrapped inside `<source_content>...</source_content>`.
4. The AI provider returns JSON which is parsed and validated strictly against `AISummaryOutput`.
5. The validated summary is saved in MongoDB `summaries` referencing both `user_id` and `file_id`.

## MongoDB Collections & Indexes

### `users`
- `_id`: `ObjectId`
- `name`: `string`
- `email`: `string` (**unique index:** `idx_users_email`)
- `password_hash`: `string` (`scrypt$...`)
- `role`: `string`
- `created_at`: `datetime (UTC)`

### `uploaded_files`
- `_id`: `ObjectId`
- `user_id`: `ObjectId` ref -> `users._id`
- `original_filename`: `string`
- `stored_filename`: `string` (UUID filename on disk)
- `file_type`: `string` (`PDF`, `DOCX`, `TXT`, `MP3`, `WAV`, `M4A`)
- `mime_type`: `string`
- `file_size`: `int` (bytes)
- `is_audio`: `bool`
- `extracted_text`: `string`
- `word_count`: `int`
- `status`: `string` (`extracted` | `transcribed`)
- `created_at`: `datetime (UTC)`
- **Indexes:** `(user_id ASC, created_at DESC)`

### `summaries`
- `_id`: `ObjectId`
- `user_id`: `ObjectId` ref -> `users._id`
- `file_id`: `ObjectId` ref -> `uploaded_files._id`
- `source_filename`: `string`
- `source_file_type`: `string`
- `title`: `string`
- `content_type`: `lecture` | `meeting` | `document`
- `summary_length`: `short` | `detailed`
- `executive_summary`: `string`
- `key_points`: `list[str]`
- `action_items`: `list[{task, owner, due_date, priority}]`
- `lecture_notes`: `string`
- `meeting_minutes`: `{agenda, decisions, discussion_highlights}`
- `important_questions`: `list[str]`
- `keywords`: `list[str]`
- `ai_provider`: `string`
- `ai_model`: `string`
- `source_truncated`: `bool`
- `created_at`: `datetime (UTC)`
- **Indexes:** `(user_id ASC, created_at DESC)`, `(file_id ASC)`, text index on `(title, executive_summary, keywords)`.
