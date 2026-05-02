"""FastAPI app entry — wires storage, whisper, routes, and static frontend."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.routes import build_router
from app.storage import Storage
from app.whisper_engine import WhisperEngine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
FRONTEND_DIR = PROJECT_ROOT / "frontend"

storage = Storage(data_dir=DATA_DIR)
engine = WhisperEngine(model_name=os.environ.get("WHISPER_MODEL", "small"))

app = FastAPI(title="Keyword Listener")
app.include_router(build_router(storage=storage, engine=engine))
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
