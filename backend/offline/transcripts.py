"""Read saved Gipformer JSONL without applying the live WAV normalization policy."""

import json
from pathlib import Path

from app.audio.gipformer import MODEL_ID
from app.audio.normalizer import normalize_transcript


def format_channel_transcript(record: dict, *, normalize: bool = True) -> dict:
    lines = [
        f"[{segment['start']:g}–{segment['end']:g}s] Kênh {segment['channel']}: {segment['text']}"
        for segment in record["segments"]
        if segment["text"].strip()
    ]
    text = "\n".join(lines)
    return {
        "text": normalize_transcript(text) if normalize else text,
        "duration_seconds": record["duration_seconds"],
    }


def read_gipformer_transcripts(paths: list[Path]) -> dict[str, dict]:
    transcripts = {}
    for path in paths:
        with path.open(encoding="utf-8") as handle:
            for index, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                    name = record["File_Name"]
                    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".wav"):
                        raise ValueError("File_Name phải là tên file WAV")
                    if record.get("model") != MODEL_ID:
                        raise ValueError("model transcript không phải Gipformer")
                    if name in transcripts:
                        raise ValueError(f"File_Name trùng: {name}")
                    if not isinstance(record["segments"], list):
                        raise ValueError("segments phải là danh sách")
                    duration = record["duration_seconds"]
                    if type(duration) not in (int, float) or not (0 < duration < float("inf")):
                        raise ValueError("duration_seconds phải là số dương hữu hạn")
                    transcripts[name] = format_channel_transcript(record, normalize=False)
                except (KeyError, TypeError, AttributeError, ValueError) as exc:
                    raise ValueError(f"{path}, dòng {index}: {exc}") from exc
    return transcripts
