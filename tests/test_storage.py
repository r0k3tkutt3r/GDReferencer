import io
import json
from pathlib import Path

import pytest

from app.storage import (
    Storage,
    InvalidFilenameError,
    UnsupportedExtensionError,
    UploadTooLargeError,
)


@pytest.fixture
def store(tmp_path: Path) -> Storage:
    return Storage(data_dir=tmp_path)


def test_empty_on_first_load(store: Storage):
    assert store.list_mappings() == []


def test_add_and_list_mapping(store: Storage):
    sound_bytes = b"RIFF\x00\x00\x00\x00WAVE" + b"\x00" * 100
    mapping = store.add_mapping(
        keyword="hello",
        original_filename="chime.wav",
        sound_bytes=sound_bytes,
    )
    assert mapping["keyword"] == "hello"
    assert mapping["original_filename"] == "chime.wav"
    assert mapping["sound_file"].endswith(".wav")
    assert "id" in mapping

    listed = store.list_mappings()
    assert len(listed) == 1
    for k, v in mapping.items():
        assert listed[0][k] == v
    assert listed[0]["missing"] is False


def test_persists_across_instances(tmp_path: Path):
    s1 = Storage(data_dir=tmp_path)
    s1.add_mapping(keyword="alarm", original_filename="alert.mp3", sound_bytes=b"fake-mp3")

    s2 = Storage(data_dir=tmp_path)
    listed = s2.list_mappings()
    assert len(listed) == 1
    assert listed[0]["keyword"] == "alarm"


def test_delete_mapping_removes_file(store: Storage):
    mapping = store.add_mapping(
        keyword="hi", original_filename="x.wav", sound_bytes=b"data"
    )
    sound_path = store.sound_path(mapping["sound_file"])
    assert sound_path.exists()

    store.delete_mapping(mapping["id"])
    assert store.list_mappings() == []
    assert not sound_path.exists()


def test_delete_unknown_id_is_noop(store: Storage):
    store.delete_mapping("nonexistent")
    assert store.list_mappings() == []


def test_rejects_path_traversal(store: Storage):
    for bad in ["../evil.wav", "foo/bar.wav", "a\\b.wav", ".."]:
        with pytest.raises(InvalidFilenameError):
            store.add_mapping(keyword="x", original_filename=bad, sound_bytes=b"d")


def test_rejects_unsupported_extension(store: Storage):
    with pytest.raises(UnsupportedExtensionError):
        store.add_mapping(keyword="x", original_filename="evil.exe", sound_bytes=b"d")


def test_rejects_oversized_upload(store: Storage):
    huge = b"\x00" * (Storage.MAX_UPLOAD_BYTES + 1)
    with pytest.raises(UploadTooLargeError):
        store.add_mapping(keyword="x", original_filename="big.wav", sound_bytes=huge)


def test_corrupted_config_recovers(tmp_path: Path):
    (tmp_path / "config.json").write_text("{not json")
    s = Storage(data_dir=tmp_path)
    assert s.list_mappings() == []
    assert (tmp_path / "config.json.bak").exists()


def test_missing_sound_file_flagged(tmp_path: Path):
    (tmp_path / "sounds").mkdir()
    (tmp_path / "config.json").write_text(
        json.dumps(
            {
                "mappings": [
                    {
                        "id": "abc",
                        "keyword": "hi",
                        "sound_file": "ghost.wav",
                        "original_filename": "ghost.wav",
                    }
                ]
            }
        )
    )
    s = Storage(data_dir=tmp_path)
    listed = s.list_mappings()
    assert len(listed) == 1
    assert listed[0]["missing"] is True


def test_present_sound_file_not_flagged_missing(store: Storage):
    m = store.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    listed = store.list_mappings()
    assert listed[0].get("missing", False) is False


def test_sound_path_rejects_traversal(store: Storage):
    with pytest.raises(InvalidFilenameError):
        store.sound_path("../etc/passwd")
    with pytest.raises(InvalidFilenameError):
        store.sound_path("a/b.wav")


def test_accepts_supported_extensions(store: Storage):
    for ext in ["mp3", "wav", "ogg", "m4a"]:
        store.add_mapping(
            keyword=f"k_{ext}", original_filename=f"sound.{ext}", sound_bytes=b"data"
        )
    assert len(store.list_mappings()) == 4


def test_keyword_stripped_and_required(store: Storage):
    with pytest.raises(ValueError):
        store.add_mapping(keyword="   ", original_filename="x.wav", sound_bytes=b"d")
    m = store.add_mapping(keyword="  hello  ", original_filename="x.wav", sound_bytes=b"d")
    assert m["keyword"] == "hello"


def test_new_mapping_has_zero_offset(store: Storage):
    m = store.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    assert m["start_offset_seconds"] == 0.0
    assert store.list_mappings()[0]["start_offset_seconds"] == 0.0


def test_legacy_mapping_without_offset_defaults_to_zero(tmp_path: Path):
    (tmp_path / "sounds").mkdir()
    (tmp_path / "sounds" / "old.wav").write_bytes(b"d")
    (tmp_path / "config.json").write_text(
        json.dumps({"mappings": [{
            "id": "abc", "keyword": "hi", "sound_file": "old.wav",
            "original_filename": "old.wav",
        }]})
    )
    s = Storage(data_dir=tmp_path)
    listed = s.list_mappings()
    assert listed[0]["start_offset_seconds"] == 0.0


def test_update_mapping_offset(store: Storage):
    m = store.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    updated = store.update_mapping(m["id"], start_offset_seconds=2.5)
    assert updated is not None
    assert updated["start_offset_seconds"] == 2.5
    assert store.list_mappings()[0]["start_offset_seconds"] == 2.5


def test_update_mapping_persists(tmp_path: Path):
    s1 = Storage(data_dir=tmp_path)
    m = s1.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    s1.update_mapping(m["id"], start_offset_seconds=4.2)
    s2 = Storage(data_dir=tmp_path)
    assert s2.list_mappings()[0]["start_offset_seconds"] == 4.2


def test_update_mapping_unknown_id_returns_none(store: Storage):
    assert store.update_mapping("ghost", start_offset_seconds=1.0) is None


def test_update_mapping_rejects_negative_offset(store: Storage):
    m = store.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    with pytest.raises(ValueError):
        store.update_mapping(m["id"], start_offset_seconds=-1.0)


def test_update_mapping_rejects_non_numeric_offset(store: Storage):
    m = store.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    with pytest.raises(ValueError):
        store.update_mapping(m["id"], start_offset_seconds="2.5")


def test_update_mapping_ignores_unknown_fields(store: Storage):
    m = store.add_mapping(keyword="x", original_filename="a.wav", sound_bytes=b"d")
    # No allowed field updated → returns None (no-op)
    assert store.update_mapping(m["id"], keyword="hacked") is None
    assert store.list_mappings()[0]["keyword"] == "x"
