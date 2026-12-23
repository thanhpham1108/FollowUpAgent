#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10,<3.14"
# dependencies = [
#     "huggingface-hub>=0.20",
#     "sherpa-onnx>=1.13,<2",
#     "sherpa-onnx-core>=1.13,<2",
#     "soundfile>=0.12,<1",
# ]
# ///
"""Transcribe the remaining WAV files in filename order with Gipformer ONNX."""

import argparse
import json
import os
import sys
from pathlib import Path

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.audio.gipformer import LONG_NUMBER as LONG_NUMBER
from app.audio.gipformer import MIN_WINDOW_MILLISECONDS as MIN_WINDOW_MILLISECONDS
from app.audio.gipformer import MODEL_ID as MODEL_ID
from app.audio.gipformer import MODEL_REVISION as MODEL_REVISION
from app.audio.gipformer import WINDOW_SECONDS as WINDOW_SECONDS
from app.audio.gipformer import create_recognizer
from app.audio.gipformer import transcribe_channels as transcribe
from offline.checkpoint import locked_checkpoint
from offline.checkpoint import recover_jsonl_checkpoint as read_checkpoint

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
IMPORT_DIR = DATA_DIR / "recordings_import"
LAST_TRANSCRIBED_FILE = "22052024.wav"


def list_remaining_recordings(audio_dir):
    if not audio_dir.is_dir():
        raise ValueError(f"Không tìm thấy thư mục WAV: {audio_dir}")
    paths = sorted(
        path for path in audio_dir.glob("*.wav") if path.name > LAST_TRANSCRIBED_FILE and path.is_file()
    )
    if not paths:
        raise ValueError(f"Không có WAV sau {LAST_TRANSCRIBED_FILE} trong {audio_dir}")
    return paths


audio_batch = list_remaining_recordings


def main(args):
    paths = audio_batch(args.audio_dir)
    total = min(args.limit, len(paths)) if args.limit else len(paths)
    with locked_checkpoint(args.output) as handle:
        completed = read_checkpoint(handle, paths)
        print(f"Đã lưu {completed}/{len(paths)} WAV; mục tiêu lượt này: {total}.", flush=True)
        if completed < total:
            recognizer = create_recognizer(args.threads)
            for index, path in enumerate(paths[completed:total], completed + 1):
                record = transcribe(recognizer, path)
                handle.write((json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
                print(f"{index}/{total} {path.name}", flush=True)

    print(f"JSONL: {args.output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio-dir", type=Path, default=IMPORT_DIR / "audio")
    parser.add_argument("--output", type=Path, default=IMPORT_DIR / "gipformer_remaining.jsonl")
    parser.add_argument("--limit", type=int, default=0, help="Số file chạy thử; 0 là cả lô.")
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    if args.limit < 0 or args.threads < 1:
        parser.error("--limit phải >= 0 và --threads phải lớn hơn 0.")
    if args.output.suffix.lower() != ".jsonl":
        parser.error("--output phải có đuôi .jsonl.")
    try:
        main(args)
    except (OSError, ValueError) as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        raise SystemExit(1) from error
