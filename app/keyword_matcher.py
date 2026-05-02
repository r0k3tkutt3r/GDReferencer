"""Word-boundary keyword matching with per-keyword debounce."""

from __future__ import annotations

import re
import time
from typing import Callable


class KeywordMatcher:
    def __init__(
        self,
        debounce_seconds: float = 2.0,
        now_fn: Callable[[], float] = time.monotonic,
    ):
        self._debounce = debounce_seconds
        self._now = now_fn
        self._keywords: list[tuple[str, str, re.Pattern[str]]] = []
        self._last_fired: dict[str, float] = {}
        self._signature: tuple[tuple[str, str], ...] = ()

    def set_keywords(self, items: list[tuple[str, str]]) -> None:
        signature = tuple((mid, kw) for mid, kw in items)
        if signature == self._signature:
            return
        self._signature = signature
        self._keywords = [
            (mid, kw, re.compile(rf"\b{re.escape(kw)}\b", re.IGNORECASE))
            for mid, kw in items
        ]
        self._last_fired.clear()

    def match(self, text: str) -> list[tuple[str, str]]:
        if not text or not self._keywords:
            return []
        now = self._now()
        results: list[tuple[str, str]] = []
        for mid, keyword, pattern in self._keywords:
            if not pattern.search(text):
                continue
            last = self._last_fired.get(mid, float("-inf"))
            if now - last < self._debounce:
                continue
            self._last_fired[mid] = now
            results.append((mid, keyword))
        return results
