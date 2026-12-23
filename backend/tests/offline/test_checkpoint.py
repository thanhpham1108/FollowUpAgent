import json
import sys
from pathlib import Path

import pytest

from app.audio.gipformer import MODEL_REVISION
from offline.checkpoint import locked_checkpoint, recover_jsonl_checkpoint


def _record(name: str, revision: str = MODEL_REVISION) -> str:
    return json.dumps(
        {
            "File_Name": name,
            "model_revision": revision,
            "segments": [],
        },
        ensure_ascii=False,
    )


def test_recover_jsonl_checkpoint_truncates_only_incomplete_final_line(
    tmp_path: Path,
) -> None:
    ckpt = tmp_path / "out.jsonl"
    paths = [tmp_path / "a.wav", tmp_path / "b.wav"]
    valid_line = (_record("a.wav") + "\n").encode("utf-8")
    partial_line = b'{"File_Name": "b.wav", "model_revi'
    ckpt.write_bytes(valid_line + partial_line)

    with ckpt.open("r+b") as handle:
        completed = recover_jsonl_checkpoint(handle, paths)

    assert completed == 1
    assert ckpt.read_bytes() == valid_line


def test_recover_jsonl_checkpoint_rejects_wrong_revision_intact(
    tmp_path: Path,
) -> None:
    ckpt = tmp_path / "wrong_rev.jsonl"
    paths = [tmp_path / "a.wav"]
    raw = (_record("a.wav", revision="wrong-revision") + "\n").encode("utf-8")
    ckpt.write_bytes(raw)

    with ckpt.open("r+b") as handle:
        with pytest.raises(ValueError, match="JSONL không khớp lô WAV"):
            recover_jsonl_checkpoint(handle, paths)

    assert ckpt.read_bytes() == raw


def test_recover_jsonl_checkpoint_rejects_filename_mismatch_intact(
    tmp_path: Path,
) -> None:
    ckpt = tmp_path / "mismatch.jsonl"
    paths = [tmp_path / "expected.wav"]
    raw = (_record("other.wav") + "\n").encode("utf-8")
    ckpt.write_bytes(raw)

    with ckpt.open("r+b") as handle:
        with pytest.raises(ValueError, match="JSONL không khớp lô WAV"):
            recover_jsonl_checkpoint(handle, paths)

    assert ckpt.read_bytes() == raw


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl locking is Unix-only")
def test_locked_checkpoint_blocks_second_simultaneous_writer(tmp_path: Path) -> None:
    ckpt = tmp_path / "locked.jsonl"

    with locked_checkpoint(ckpt):
        with pytest.raises(ValueError, match="Đã có job ghi vào"):
            with locked_checkpoint(ckpt):
                pass
