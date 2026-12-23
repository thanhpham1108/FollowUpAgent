#!/usr/bin/env python3
"""Generate AI labels with the HR LLM from Gipformer transcripts or local WAVs."""

import argparse
import asyncio
import sys
from pathlib import Path

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from offline.label_calls import (
    DEFAULT_AUDIO_DIR,
    DEFAULT_EXPECTED_COUNT,
    DEFAULT_OUTPUT_CSV,
)
from offline.label_calls import MAX_CONSECUTIVE_ERRORS as MAX_CONSECUTIVE_ERRORS
from offline.label_calls import label_recordings as main
from offline.label_files import COLUMNS as COLUMNS
from offline.label_files import ERROR_COLUMNS as ERROR_COLUMNS
from offline.label_files import append_review_or_error as log_error
from offline.label_files import read_completed_filenames as read_completed
from offline.transcripts import format_channel_transcript as format_gipformer
from offline.transcripts import read_gipformer_transcripts as read_gipformer_transcripts

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

__all__ = [
    "main",
    "parse_args",
    "read_gipformer_transcripts",
    "format_gipformer",
    "log_error",
    "read_completed",
    "COLUMNS",
    "ERROR_COLUMNS",
    "DEFAULT_AUDIO_DIR",
    "DEFAULT_OUTPUT_CSV",
    "DEFAULT_EXPECTED_COUNT",
    "MAX_CONSECUTIVE_ERRORS",
]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Tạo nhãn AI bằng Gipformer và Ollama")
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--audio-dir", type=Path, default=DEFAULT_AUDIO_DIR, help="Thư mục WAV cần chép bằng Gipformer"
    )
    source.add_argument(
        "--transcripts", type=Path, nargs="+", help="Một hoặc nhiều file JSONL đã chép bằng Gipformer"
    )
    parser.add_argument("--threads", type=int, default=4, help="Số luồng CPU cho Gipformer khi đọc WAV")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV, help="CSV kết quả")
    parser.add_argument("--limit", type=int, default=0, help="Số file đầu tiên cần xử lý; 0 là tất cả")
    parser.add_argument(
        "--resume",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Tiếp tục CSV hiện có; dùng --no-resume để tạo file mới",
    )
    parser.add_argument("--expected-count", type=int, help="Số bản ghi mong đợi trong lô trước khi bắt đầu")
    args = parser.parse_args(argv)
    if args.limit < 0 or (args.expected_count is not None and args.expected_count <= 0):
        parser.error("--limit phải >= 0 và --expected-count phải > 0")
    if args.threads < 1:
        parser.error("--threads phải > 0")
    if args.expected_count is None and not args.transcripts and args.audio_dir.resolve() == DEFAULT_AUDIO_DIR:
        args.expected_count = DEFAULT_EXPECTED_COUNT
    return args


if __name__ == "__main__":
    args = parse_args()
    raise SystemExit(
        asyncio.run(
            main(
                args.audio_dir,
                args.output,
                args.limit,
                args.resume,
                args.expected_count,
                transcript_paths=args.transcripts,
                threads=args.threads,
            )
        )
    )
