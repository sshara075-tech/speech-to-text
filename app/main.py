import asyncio
import json
from pathlib import Path
from typing import List, Optional

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import stt
from .db import SessionLocal, Transcription, init_db

SAMPLE_RATE = 16000
PARTIAL_EVERY = int(1.5 * SAMPLE_RATE)   # run a live (partial) decode every ~1.5 s of new audio
PARTIAL_WINDOW = 20 * SAMPLE_RATE        # live view only decodes the last 20 s
MAX_SECONDS = 120                        # hard cap per recording

BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title="Speech to Text")


@app.on_event("startup")
async def startup() -> None:
    init_db()
    # Warm up the model in the background so the first recording isn't slow.
    asyncio.get_event_loop().run_in_executor(None, stt.get_model)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------- schemas
class TranscriptionIn(BaseModel):
    title: str = Field(default="Untitled", max_length=200)
    text: str = ""


class TranscriptionUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    text: Optional[str] = None


# ---------------------------------------------------------------- CRUD API
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/transcriptions")
def list_transcriptions(q: str = "", limit: int = 100, db: Session = Depends(get_db)):
    stmt = select(Transcription).order_by(Transcription.created_at.desc()).limit(min(limit, 500))
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Transcription.text.ilike(like) | Transcription.title.ilike(like))
    return [t.to_dict() for t in db.scalars(stmt)]


@app.get("/api/transcriptions/{tid}")
def get_transcription(tid: int, db: Session = Depends(get_db)):
    t = db.get(Transcription, tid)
    if not t:
        raise HTTPException(404, "Not found")
    return t.to_dict()


@app.post("/api/transcriptions", status_code=201)
def create_transcription(body: TranscriptionIn, db: Session = Depends(get_db)):
    t = Transcription(title=body.title, text=body.text)
    db.add(t)
    db.commit()
    return t.to_dict()


@app.put("/api/transcriptions/{tid}")
def update_transcription(tid: int, body: TranscriptionUpdate, db: Session = Depends(get_db)):
    t = db.get(Transcription, tid)
    if not t:
        raise HTTPException(404, "Not found")
    if body.title is not None:
        t.title = body.title
    if body.text is not None:
        t.text = body.text
    db.commit()
    return t.to_dict()


@app.delete("/api/transcriptions/{tid}", status_code=204)
def delete_transcription(tid: int, db: Session = Depends(get_db)):
    t = db.get(Transcription, tid)
    if not t:
        raise HTTPException(404, "Not found")
    db.delete(t)
    db.commit()


# ---------------------------------------------------------------- real-time WebSocket
@app.websocket("/ws/transcribe")
async def ws_transcribe(ws: WebSocket):
    """
    Protocol
      client -> server : binary frames = little-endian int16 mono PCM @ 16 kHz
                         text frame  '{"type":"stop"}' = finish and save
      server -> client : {"type":"partial","text":...}  live text while speaking
                         {"type":"final","id":...,"text":...,"language":...} saved result
    """
    await ws.accept()
    buf = np.zeros(0, dtype=np.float32)
    last_decode_at = 0
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                return

            if msg.get("bytes"):
                chunk = np.frombuffer(msg["bytes"], dtype=np.int16).astype(np.float32) / 32768.0
                buf = np.concatenate([buf, chunk])
                if buf.size > MAX_SECONDS * SAMPLE_RATE:
                    await ws.send_text(json.dumps({"type": "error", "message": "Recording too long"}))
                    break
                if buf.size - last_decode_at >= PARTIAL_EVERY:
                    last_decode_at = buf.size
                    text, _ = await asyncio.to_thread(stt.transcribe, buf[-PARTIAL_WINDOW:], True)
                    await ws.send_text(json.dumps({"type": "partial", "text": text}))

            elif msg.get("text"):
                if json.loads(msg["text"]).get("type") == "stop":
                    break

        # final, higher-quality pass over the whole recording, then save
        text, lang = await asyncio.to_thread(stt.transcribe, buf, False)
        duration = buf.size / SAMPLE_RATE
        if text:
            with SessionLocal() as db:
                t = Transcription(title="Recording", text=text, language=lang, duration_sec=duration)
                db.add(t)
                db.commit()
                t.title = f"Recording #{t.id}"
                db.commit()
                payload = {"type": "final", **t.to_dict()}
        else:
            payload = {"type": "final", "id": None, "text": "", "language": lang}
        await ws.send_text(json.dumps(payload))
    except WebSocketDisconnect:
        pass


# ---------------------------------------------------------------- frontend
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE_DIR / "static" / "index.html")
