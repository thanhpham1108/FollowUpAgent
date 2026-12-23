import json
from pathlib import Path

import pytest

from app.audio.gipformer import MODEL_ID
from offline.transcripts import format_channel_transcript, read_gipformer_transcripts


def _make_record(
    name: str = "call_1.wav",
    *,
    model: str = MODEL_ID,
    duration_seconds: object = 12.5,
    text: str = "em lam o lắc xe",
) -> dict:
    return {
        "File_Name": name,
        "model": model,
        "duration_seconds": duration_seconds,
        "segments": [
            {"start": 0.0, "end": 2.5, "channel": 0, "text": text},
        ],
    }


def _write_jsonl(path: Path, records: list[dict]) -> None:
    content = "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"
    path.write_text(content, encoding="utf-8")


def test_read_gipformer_transcripts_keeps_raw_text_while_format_normalizes(
    tmp_path: Path,
) -> None:
    jsonl = tmp_path / "transcripts.jsonl"
    record = _make_record(text="em lam o lắc xe")
    _write_jsonl(jsonl, [record])

    raw_map = read_gipformer_transcripts([jsonl])
    normalized = format_channel_transcript(record)

    assert raw_map["call_1.wav"]["duration_seconds"] == 12.5
    assert raw_map["call_1.wav"]["text"] == "[0–2.5s] Kênh 0: em lam o lắc xe"
    assert "Luxshare" in normalized["text"]


def test_read_gipformer_transcripts_rejects_duplicate_filename(tmp_path: Path) -> None:
    jsonl = tmp_path / "dup.jsonl"
    _write_jsonl(jsonl, [_make_record("a.wav"), _make_record("a.wav")])

    with pytest.raises(ValueError, match="File_Name trùng"):
        read_gipformer_transcripts([jsonl])


def test_read_gipformer_transcripts_rejects_unexpected_model(tmp_path: Path) -> None:
    jsonl = tmp_path / "bad_model.jsonl"
    _write_jsonl(jsonl, [_make_record(model="other/model")])

    with pytest.raises(ValueError, match="model transcript không phải Gipformer"):
        read_gipformer_transcripts([jsonl])


@pytest.mark.parametrize("bad_duration", [0, -1.5, True, "12.5"])
def test_read_gipformer_transcripts_rejects_invalid_duration(
    tmp_path: Path,
    bad_duration: object,
) -> None:
    jsonl = tmp_path / "bad_dur.jsonl"
    _write_jsonl(jsonl, [_make_record(duration_seconds=bad_duration)])

    with pytest.raises(ValueError, match="duration_seconds"):
        read_gipformer_transcripts([jsonl])
