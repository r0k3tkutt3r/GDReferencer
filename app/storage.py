"""Local persistence for keyword→sound mappings and uploaded sound files."""

from __future__ import annotations

import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class StorageError(Exception):
    pass


class InvalidFilenameError(StorageError):
    pass


class UnsupportedExtensionError(StorageError):
    pass


class UploadTooLargeError(StorageError):
    pass


_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9._-]+$")


class Storage:
    SUPPORTED_EXTENSIONS = {"mp3", "wav", "ogg", "m4a"}
    MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.sounds_dir = self.data_dir / "sounds"
        self.config_path = self.data_dir / "config.json"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.sounds_dir.mkdir(parents=True, exist_ok=True)

    def list_mappings(self) -> list[dict[str, Any]]:
        config = self._read_config()
        result = []
        for m in config.get("mappings", []):
            entry = dict(m)
            entry.setdefault("start_offset_seconds", 0.0)
            entry.setdefault("play_duration_seconds", 0.0)
            entry["missing"] = not (self.sounds_dir / m["sound_file"]).exists()
            result.append(entry)
        return result

    def add_mapping(
        self, keyword: str, original_filename: str, sound_bytes: bytes
    ) -> dict[str, Any]:
        keyword = keyword.strip()
        if not keyword:
            raise ValueError("keyword is required")

        if len(sound_bytes) > self.MAX_UPLOAD_BYTES:
            raise UploadTooLargeError(
                f"upload exceeds {self.MAX_UPLOAD_BYTES} bytes"
            )

        self._validate_filename(original_filename)
        ext = original_filename.rsplit(".", 1)[-1].lower()
        if ext not in self.SUPPORTED_EXTENSIONS:
            raise UnsupportedExtensionError(f"unsupported extension: .{ext}")

        mapping_id = str(uuid.uuid4())
        stored_filename = f"{mapping_id}.{ext}"
        (self.sounds_dir / stored_filename).write_bytes(sound_bytes)

        config = self._read_config()
        mapping = {
            "id": mapping_id,
            "keyword": keyword,
            "sound_file": stored_filename,
            "original_filename": original_filename,
            "start_offset_seconds": 0.0,
            "play_duration_seconds": 0.0,
        }
        config.setdefault("mappings", []).append(mapping)
        self._write_config(config)
        return mapping

    def update_mapping(self, mapping_id: str, **fields: Any) -> dict[str, Any] | None:
        """Update specific fields on a mapping. Returns the updated mapping
        or None if no mapping with that id exists. Only fields in ALLOWED are kept."""
        ALLOWED = {"start_offset_seconds", "play_duration_seconds"}
        cleaned: dict[str, Any] = {}
        for k, v in fields.items():
            if k not in ALLOWED:
                continue
            if k == "start_offset_seconds":
                if not isinstance(v, (int, float)) or v < 0:
                    raise ValueError("start_offset_seconds must be non-negative number")
                cleaned[k] = float(v)
            if k == "play_duration_seconds":
                if not isinstance(v, (int, float)) or v < 0:
                    raise ValueError("play_duration_seconds must be non-negative number")
                cleaned[k] = float(v)

        if not cleaned:
            return None

        config = self._read_config()
        updated = None
        for m in config.get("mappings", []):
            if m["id"] == mapping_id:
                m.update(cleaned)
                updated = dict(m)
                break
        if updated is None:
            return None
        self._write_config(config)
        updated.setdefault("start_offset_seconds", 0.0)
        updated["missing"] = not (self.sounds_dir / updated["sound_file"]).exists()
        return updated

    def delete_mapping(self, mapping_id: str) -> None:
        config = self._read_config()
        kept = []
        for m in config.get("mappings", []):
            if m["id"] == mapping_id:
                sound_path = self.sounds_dir / m["sound_file"]
                if sound_path.exists():
                    try:
                        sound_path.unlink()
                    except OSError as e:
                        logger.warning("failed to delete sound file %s: %s", sound_path, e)
            else:
                kept.append(m)
        config["mappings"] = kept
        self._write_config(config)

    def sound_path(self, filename: str) -> Path:
        self._validate_filename(filename)
        return self.sounds_dir / filename

    def _read_config(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return {"mappings": []}
        try:
            return json.loads(self.config_path.read_text())
        except (json.JSONDecodeError, OSError) as e:
            backup = self.config_path.with_suffix(".json.bak")
            logger.warning(
                "config.json unreadable (%s); backing up to %s and starting fresh",
                e,
                backup,
            )
            try:
                self.config_path.rename(backup)
            except OSError:
                pass
            return {"mappings": []}

    def _write_config(self, config: dict[str, Any]) -> None:
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(config, indent=2))
        tmp.replace(self.config_path)

    @staticmethod
    def _validate_filename(name: str) -> None:
        if not name or name in {".", ".."} or not _SAFE_FILENAME.match(name):
            raise InvalidFilenameError(f"invalid filename: {name!r}")
