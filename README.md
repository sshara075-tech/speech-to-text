# Speech to Text - Real-time Multilingual Transcription

A web app where you speak (Hindi, English, or a mix) and see the words appear live.
Every recording is saved to a relational database and shown in a dashboard with full CRUD.

**Stack:** Python, FastAPI, WebSockets, faster-whisper (open-source Whisper), SQLAlchemy,
SQLite (local) / PostgreSQL (deployed), vanilla JS front end.

## How it works

```
Browser mic -> AudioWorklet -> resample to 16 kHz PCM -> WebSocket /ws/transcribe
   -> FastAPI buffers audio -> every ~1.5 s: fast decode of the latest 20 s -> "partial" text shown live
   -> on Stop: one high-quality decode of the whole recording -> saved to DB -> "final" text
Dashboard (REST /api/transcriptions): list + search, create, edit, delete
```

- **Real-time:** the server sends partial text while you are still speaking.
- **Multilingual:** Whisper auto-detects language; a Hinglish prompt nudges it to write mixed
  Hindi/English in Roman letters. Set `TRANSCRIBE_LANGUAGE=hi` to get Devanagari instead.
- **No paid API:** the model runs on your own server (CPU, int8).

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Open http://localhost:8000 (browsers allow the microphone on localhost). The first start
downloads the Whisper model (~150 MB for `base`).

Use PostgreSQL instead of SQLite by setting `DATABASE_URL`, e.g.
`postgresql://user:password@localhost:5432/stt`. Tables are created automatically.

## REST API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/transcriptions?q=` | list / search history |
| GET | `/api/transcriptions/{id}` | read one |
| POST | `/api/transcriptions` | create `{title, text}` |
| PUT | `/api/transcriptions/{id}` | update `{title?, text?}` |
| DELETE | `/api/transcriptions/{id}` | delete |
| WS | `/ws/transcribe` | live audio in, partial/final text out |

## Deploy (free): Hugging Face Spaces + Neon/Supabase Postgres

1. Create a free PostgreSQL database (Neon or Supabase) and copy its connection string.
2. Create a new **Space** on huggingface.co, SDK = **Docker**.
3. Add this block at the very top of `README.md` in the Space repo:
   ```
   ---
   title: Speech to Text
   sdk: docker
   app_port: 7860
   ---
   ```
4. In the Space -> Settings -> Variables and secrets, add secret `DATABASE_URL`
   (and optionally `WHISPER_MODEL=small`).
5. Push this code to the Space. It builds the Docker image and gives you an HTTPS URL
   (HTTPS is required for microphone access on a public site).

Render / Railway / Fly.io also work with the same Dockerfile (set the port to match).

## Known limitations

- CPU transcription of live partials has about 1-3 s of lag; `base` is fast, `small` is more accurate.
- Heavy Hindi-English code-switching is the hardest case for any Whisper model;
  results are good, not perfect.
- Recordings are capped at 2 minutes; there is no user login (all history is shared).
- Possible next steps: auth, audio upload, export to .txt, tests, speaker labels.
