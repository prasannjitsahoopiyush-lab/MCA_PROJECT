# Security Review Checklist — AI Meeting & Lecture Summarizer

Run this checklist before declaring any release or major feature complete.

## 1. Secrets & Configuration
- [ ] No API keys, JWT secrets, or database passwords hardcoded in source code.
- [ ] `.env` is listed in `.gitignore` and is not committed.
- [ ] `.env.example` contains only placeholder values, never real credentials.
- [ ] Backend does not expose environment secrets in `/api/health`, error messages, or logs.

## 2. Authentication & Authorization
- [ ] Passwords hashed using a strong slow hash (`scrypt` with unique salt per user).
- [ ] Password comparisons use constant-time `hmac.compare_digest`.
- [ ] JWT tokens include `exp` and `sub`, and signature verification is strictly enforced.
- [ ] Every protected endpoint checks `current_user` via FastAPI dependency injection.
- [ ] Every file and summary query filters by `user_id` (prevents IDOR / broken object-level authorization).

## 3. File Upload Security
- [ ] Strict extension allowlist: `.pdf`, `.docx`, `.txt`, `.mp3`, `.wav`, `.m4a`.
- [ ] File signature / magic bytes verified for binary formats (PDF, DOCX/ZIP, MP3, WAV, M4A).
- [ ] File size enforced via `MAX_FILE_SIZE_MB` during streaming read (returns `413` if exceeded).
- [ ] Empty files rejected (`400`).
- [ ] Stored filenames use `uuid4` + validated extension; original filename sanitized and never used as a filesystem path.
- [ ] Resolved file path verified to remain inside `UPLOAD_DIR` (blocks path traversal).
- [ ] Deleted files are removed cleanly from both MongoDB and disk.

## 4. Input Validation & Injection Protection
- [ ] All request bodies validated by Pydantic v2 schemas with length and enum limits.
- [ ] MongoDB search queries escape regex characters using `re.escape` (prevents ReDoS / injection).
- [ ] No raw `$where` or untrusted MongoDB operator keys accepted from user input.
- [ ] Frontend renders all user/AI strings safely via `textContent` or HTML escaping (no DOM XSS).
- [ ] Download `Content-Disposition` filename sanitized to strip path separators and control characters.

## 5. AI Security & Reliability
- [ ] Source document text is delimited as untrusted data inside prompts (mitigates prompt injection).
- [ ] AI output strictly parsed and validated against Pydantic schema (`AISummaryOutput`).
- [ ] No fake/mock summaries or transcripts returned when AI credentials are missing or upstream fails.
- [ ] Upstream timeouts configured on all outbound AI HTTP requests.

## 6. HTTP & Deployment Hardening
- [ ] Security headers set (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Content-Security-Policy`).
- [ ] CORS origins restricted via `ALLOWED_ORIGINS` env var (no wildcard `*` with credentials).
- [ ] Global exception handler suppresses stack traces from API responses in production.
- [ ] `requirements.txt` contains only necessary dependencies.
