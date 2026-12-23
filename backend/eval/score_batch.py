#!/usr/bin/env python3
"""Score saved call decisions against human or model reference labels."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from zipfile import BadZipFile

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eval.label_io import (
    AI_COLUMNS,
    HUMAN_COLUMNS,
    REFERENCE_COLUMNS,
    read_errors,
    read_labels,
    write_confusion,
    write_csv,
)
from eval.label_io import cell_text as cell_text
from eval.label_io import find_sidecar as sidecar
from eval.label_io import read_label_rows as read_sheet
from eval.label_io import read_latest_outcomes as read_trace
from eval.metrics import (
    ACTION_BY_REASON,
    ACTIONS,
)
from eval.metrics import ratio as ratio
from eval.metrics import reason_scores as reason_scores
from eval.metrics import review_signal as review_signal
from eval.metrics import score_call_decisions as score

__all__ = [
    "main",
    "score",
    "read_labels",
    "read_trace",
    "read_errors",
    "read_sheet",
    "cell_text",
    "ratio",
    "review_signal",
    "reason_scores",
    "write_csv",
    "write_confusion",
    "sidecar",
    "ACTIONS",
    "ACTION_BY_REASON",
    "AI_COLUMNS",
    "REFERENCE_COLUMNS",
    "HUMAN_COLUMNS",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    reference_input = parser.add_mutually_exclusive_group(required=True)
    reference_input.add_argument("--human", type=Path, help="Excel hoặc CSV có nhãn người")
    reference_input.add_argument(
        "--reference", type=Path, help="Excel hoặc CSV dùng AI_Reason_Code làm nhãn chuẩn"
    )
    parser.add_argument("--ai", required=True, type=Path, help="Excel hoặc CSV kết quả AI cần chấm")
    parser.add_argument("--out-dir", required=True, type=Path, help="Thư mục ghi báo cáo")
    parser.add_argument("--trace", type=Path, help="Decision trace JSONL; mặc định tìm cạnh CSV AI")
    parser.add_argument("--error-log", type=Path, help="Error log CSV; mặc định tìm cạnh CSV AI")
    args = parser.parse_args()

    reference_key = "reference" if args.reference else "human"
    reference_path = args.reference or args.human
    columns = REFERENCE_COLUMNS if args.reference else HUMAN_COLUMNS
    reference_label = "tham chiếu" if args.reference else "người"
    try:
        trace = sidecar(args.trace, args.ai, "_decision_trace.jsonl")
        error_log = sidecar(args.error_log, args.ai, "_error_log.csv")
        report, reason_matrix, action_matrix, cases = score(
            read_labels(reference_path, columns),
            read_labels(args.ai, AI_COLUMNS),
            read_trace(trace),
            read_errors(error_log),
            reference_key=reference_key,
        )
        report["inputs"] = {
            reference_key: str(reference_path),
            "ai": str(args.ai),
            "trace": str(trace) if trace else None,
            "error_log": str(error_log) if error_log else None,
        }
        if args.reference:
            report["inputs"]["reference_reason_column"] = REFERENCE_COLUMNS["reason"][0]
        paths = {
            key: args.out_dir / name
            for key, name in (
                ("reason", "reason_confusion.csv"),
                ("action", "action_confusion.csv"),
                ("cases", "cases_to_review.csv"),
                ("metrics", "metrics.json"),
            )
        }
        inputs = {p.resolve() for p in (reference_path, args.ai, trace, error_log) if p is not None}
        if any(path.resolve() in inputs for path in paths.values()):
            raise ValueError("Thư mục đích sẽ ghi đè một file đầu vào.")

        args.out_dir.mkdir(parents=True, exist_ok=True)
        reference_title = reference_key.title()
        row_header = f"{reference_title} / AI"
        case_columns = (
            "File_Name",
            f"{reference_title}_Reason_Code",
            f"{reference_title}_Action",
            "AI_Reason_Code",
            "AI_Action",
            "AI_Outcome",
            "AI_Needs_Review",
            "Reference_Review_Status" if args.reference else "Human_Review_Flag",
            "Issues",
        )
        write_confusion(paths["reason"], ACTION_BY_REASON, reason_matrix, row_header)
        write_confusion(paths["action"], ACTIONS, action_matrix, row_header)
        write_csv(paths["cases"], case_columns, cases)
        paths["metrics"].write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, csv.Error, BadZipFile) as exc:
        print(f"Lỗi chấm offline: {exc}", file=sys.stderr)
        return 2

    files = report["files"]
    scored = files["ai_on_labeled_files"]["scored"]
    print(
        f"Đã chấm {scored}/{files[f'{reference_key}_labeled']} file có nhãn {reference_label}. Báo cáo ở {args.out_dir}."
    )
    if not scored:
        print(f"Chưa có cặp nhãn {reference_label} và kết quả AI hợp lệ để tính điểm.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
