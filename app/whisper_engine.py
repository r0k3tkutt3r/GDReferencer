"""Wrapper around openai-whisper. Loads model once at import."""

from __future__ import annotations

import logging
import os
import sys

import numpy as np

logger = logging.getLogger(__name__)


def _ensure_ssl_cert_env() -> None:
    """Point Python's SSL stack at certifi's bundle if not already set.
    Avoids 'self-signed certificate in chain' errors on the first model
    download in environments where the OS trust store is incomplete."""
    if os.environ.get("SSL_CERT_FILE"):
        return
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
        os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except ImportError:
        pass


class WhisperEngine:
    def __init__(self, model_name: str = "base"):
        _ensure_ssl_cert_env()
        try:
            import whisper
        except ImportError as e:
            print(f"openai-whisper not installed: {e}", file=sys.stderr)
            raise SystemExit(1)

        try:
            logger.info("loading whisper model %r (first run downloads ~150MB)", model_name)
            self._model = whisper.load_model(model_name)
        except Exception as e:
            print(
                f"failed to load whisper model {model_name!r}: {e}\n"
                "check internet connection on first run.",
                file=sys.stderr,
            )
            raise SystemExit(1)

    def transcribe(self, audio: np.ndarray, initial_prompt: str | None = None) -> str:
        # whisper expects float32 mono at 16kHz, range [-1, 1]
        if audio.dtype != np.float32:
            audio = audio.astype(np.float32)
        kwargs: dict = dict(
            language="en",
            fp16=False,
            no_speech_threshold=0.6,
            condition_on_previous_text=False,
            temperature=0.0,
        )
        if initial_prompt:
            kwargs["initial_prompt"] = initial_prompt
        result = self._model.transcribe(audio, **kwargs)
        return (result.get("text") or "").strip()
