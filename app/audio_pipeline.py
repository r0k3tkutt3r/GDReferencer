"""Per-connection sliding-window audio pipeline driving Whisper + matcher."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from typing import Awaitable, Callable

import numpy as np

from app.keyword_matcher import KeywordMatcher
from app.whisper_engine import WhisperEngine

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
WINDOW_SECONDS = 3.0
HOP_SECONDS = 1.0
DEBOUNCE_SECONDS = 2.0
WINDOW_SAMPLES = int(SAMPLE_RATE * WINDOW_SECONDS)


DetectionCallback = Callable[[str, str], Awaitable[None]]
TranscriptCallback = Callable[[str], Awaitable[None]]
KeywordsProvider = Callable[[], list[tuple[str, str]]]


class AudioPipeline:
    """Owns the audio buffer + a periodic transcription task for one connection."""

    def __init__(
        self,
        engine: WhisperEngine,
        keywords_provider: KeywordsProvider,
        on_detection: DetectionCallback,
        on_transcript: TranscriptCallback | None = None,
    ):
        self._engine = engine
        self._keywords_provider = keywords_provider
        self._on_detection = on_detection
        self._on_transcript = on_transcript
        self._matcher = KeywordMatcher(debounce_seconds=DEBOUNCE_SECONDS)
        self._buffer: deque[float] = deque(maxlen=WINDOW_SAMPLES)
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._inferencing = False
        self._behind_logged_at = 0.0

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
            self._task = None

    def feed(self, samples: np.ndarray) -> None:
        # samples: float32 mono at SAMPLE_RATE
        self._buffer.extend(samples.tolist())

    async def _run(self) -> None:
        try:
            while not self._stop.is_set():
                await asyncio.sleep(HOP_SECONDS)
                if self._stop.is_set():
                    break
                await self._tick()
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("audio pipeline crashed")

    async def _tick(self) -> None:
        if self._inferencing:
            now = time.monotonic()
            if now - self._behind_logged_at > 60:
                logger.warning("whisper falling behind realtime; skipping hop")
                self._behind_logged_at = now
            return

        if len(self._buffer) == 0:
            return

        snapshot = np.array(self._buffer, dtype=np.float32)
        if snapshot.size < WINDOW_SAMPLES:
            pad = np.zeros(WINDOW_SAMPLES - snapshot.size, dtype=np.float32)
            snapshot = np.concatenate([pad, snapshot])

        keywords = self._keywords_provider()
        self._matcher.set_keywords(keywords)
        # Bias whisper's language model toward configured keywords so it produces
        # them verbatim when heard, instead of similar-sounding alternatives.
        initial_prompt = None
        if keywords:
            initial_prompt = "Words that may be mentioned: " + ", ".join(
                kw for _, kw in keywords
            ) + "."

        self._inferencing = True
        try:
            text = await asyncio.to_thread(
                self._engine.transcribe, snapshot, initial_prompt
            )
        except Exception:
            logger.exception("transcription failed; skipping window")
            return
        finally:
            self._inferencing = False

        if self._on_transcript is not None:
            try:
                await self._on_transcript(text)
            except Exception:
                logger.exception("transcript callback failed")

        if not text:
            return

        matches = self._matcher.match(text)
        logger.info(
            "transcribed=%r keywords=%s matches=%s",
            text,
            [kw for _, kw in keywords],
            [kw for _, kw in matches],
        )
        for mid, keyword in matches:
            try:
                await self._on_detection(mid, keyword)
            except Exception:
                logger.exception("detection callback failed")
