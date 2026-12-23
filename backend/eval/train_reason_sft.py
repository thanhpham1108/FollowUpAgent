#!/usr/bin/env python3
"""Train and evaluate a Gemma 4 reason-code adapter on saved Gipformer transcripts."""

from __future__ import annotations

import sys
from pathlib import Path

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training.examples import ANSWER_TOKENS as ANSWER_TOKENS
from training.examples import SEED as SEED
from training.examples import SYSTEM as SYSTEM
from training.examples import build_dataset_splits as load_splits
from training.examples import encode_reason_completion as completion_tokens
from training.examples import encode_transcript_prompt as encode_row
from training.examples import resample_training_rows as balance_train
from training.reporting import report_predictions as report_predictions
from training.reporting import save_json as save_json
from training.train_reason_sft import MODEL as MODEL
from training.train_reason_sft import MODEL_REVISION as MODEL_REVISION
from training.train_reason_sft import main
from training.train_reason_sft import train_reason_adapter as train

__all__ = [
    "main",
    "train",
    "SEED",
    "SYSTEM",
    "MODEL",
    "MODEL_REVISION",
    "ANSWER_TOKENS",
    "load_splits",
    "balance_train",
    "encode_row",
    "completion_tokens",
    "save_json",
    "report_predictions",
]


if __name__ == "__main__":
    main()
