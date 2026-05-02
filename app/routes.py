"""HTTP + WebSocket routes."""

from __future__ import annotations

import logging
import time
from typing import Any

import numpy as np
from fastapi import (
    APIRouter,
    Body,
    File,
    Form,
    HTTPException,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse

from app.audio_pipeline import AudioPipeline
from app.storage import (
    InvalidFilenameError,
    Storage,
    UnsupportedExtensionError,
    UploadTooLargeError,
)
from app.whisper_engine import WhisperEngine

logger = logging.getLogger(__name__)


def build_router(storage: Storage, engine: WhisperEngine) -> APIRouter:
    router = APIRouter()

    @router.get("/api/mappings")
    def list_mappings() -> list[dict[str, Any]]:
        return storage.list_mappings()

    @router.post("/api/mappings")
    async def add_mapping(
        keyword: str = Form(...),
        sound: UploadFile = File(...),
    ) -> dict[str, Any]:
        sound_bytes = await sound.read()
        try:
            mapping = storage.add_mapping(
                keyword=keyword,
                original_filename=sound.filename or "",
                sound_bytes=sound_bytes,
            )
        except UploadTooLargeError as e:
            raise HTTPException(status_code=413, detail=str(e))
        except UnsupportedExtensionError as e:
            raise HTTPException(status_code=415, detail=str(e))
        except InvalidFilenameError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return mapping

    @router.patch("/api/mappings/{mapping_id}")
    def update_mapping(mapping_id: str, payload: dict = Body(...)) -> dict[str, Any]:
        try:
            updated = storage.update_mapping(mapping_id, **payload)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if updated is None:
            raise HTTPException(status_code=404, detail="mapping not found or no valid fields")
        return updated

    @router.delete("/api/mappings/{mapping_id}")
    def delete_mapping(mapping_id: str) -> dict[str, str]:
        storage.delete_mapping(mapping_id)
        return {"status": "ok"}

    @router.get("/api/sounds/{filename}")
    def serve_sound(filename: str):
        try:
            path = storage.sound_path(filename)
        except InvalidFilenameError:
            raise HTTPException(status_code=400, detail="invalid filename")
        if not path.exists():
            raise HTTPException(status_code=404, detail="sound not found")
        return FileResponse(path)

    @router.websocket("/ws/listen")
    async def listen(ws: WebSocket) -> None:
        await ws.accept()

        def keywords_provider() -> list[tuple[str, str]]:
            return [
                (m["id"], m["keyword"])
                for m in storage.list_mappings()
                if not m.get("missing")
            ]

        async def on_detection(mapping_id: str, keyword: str) -> None:
            try:
                await ws.send_json(
                    {
                        "type": "detection",
                        "mapping_id": mapping_id,
                        "keyword": keyword,
                        "timestamp": time.time(),
                    }
                )
            except Exception:
                # WS closed mid-flight — pipeline may still be running, just swallow
                pass

        async def on_transcript(text: str) -> None:
            try:
                await ws.send_json(
                    {
                        "type": "transcript",
                        "text": text,
                        "timestamp": time.time(),
                    }
                )
            except Exception:
                pass

        pipeline = AudioPipeline(
            engine=engine,
            keywords_provider=keywords_provider,
            on_detection=on_detection,
            on_transcript=on_transcript,
        )
        pipeline.start()

        try:
            while True:
                # receive_bytes() raises WebSocketDisconnect cleanly when the
                # client goes away; ws.receive() (the low-level form) returns
                # a disconnect message that we must check by hand and is
                # easy to mishandle.
                raw = await ws.receive_bytes()
                if len(raw) % 4 != 0:
                    await ws.close(code=1003)
                    return
                samples = np.frombuffer(raw, dtype=np.float32)
                pipeline.feed(samples)
        except WebSocketDisconnect:
            logger.info("client disconnected")
        except Exception:
            logger.exception("ws handler crashed")
        finally:
            await pipeline.stop()

    return router
