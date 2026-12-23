"""Validate an ordered Gipformer prefix and repair only an unfinished final line."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path

from app.audio.gipformer import MODEL_REVISION


@contextmanager
def locked_checkpoint(output: Path):
    import fcntl

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a+b") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f"Đã có job ghi vào {output}") from exc
        yield handle


def recover_jsonl_checkpoint(handle, paths):
    handle.seek(0)
    completed = 0
    valid_end = 0
    while line := handle.readline():
        if not line.endswith(b"\n"):
            # A stopped write can leave an incomplete record at the end.
            handle.truncate(valid_end)
            print("Sẽ chạy lại file có dòng JSONL ghi dở.", file=sys.stderr)
            break
        record = json.loads(line)
        if (
            completed >= len(paths)
            or not isinstance(record, dict)
            or record.get("File_Name") != paths[completed].name
            or record.get("model_revision") != MODEL_REVISION
            or not isinstance(record.get("segments"), list)
        ):
            raise ValueError(f"JSONL không khớp lô WAV tại dòng {completed + 1}: {handle.name}")
        completed += 1
        valid_end = handle.tell()
    return completed
