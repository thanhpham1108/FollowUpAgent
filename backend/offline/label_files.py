"""Append-only batch label, review and raw decision trace files."""

import csv
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO

COLUMNS = [
    "File_Name",
    "Transcript_Cleaned",
    "AI_Status_Group",
    "AI_Reason_Code",
    "AI_Call_Decision",
    "AI_Appointment_Date",
    "AI_Follow_Up_Days",
    "AI_Summary",
    "Human_Status_Group (Điền tay)",
    "Human_Reason_Code (Điền tay)",
]
ERROR_COLUMNS = ["Time", "File_Name", "Error"]


def read_completed_filenames(output_csv: Path) -> set[str]:
    """Read successful rows and reject incompatible or ambiguous CSVs."""
    with output_csv.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"CSV {output_csv} không đúng cấu trúc cột của script hiện tại")
        completed: set[str] = set()
        for row in reader:
            name = row["File_Name"]
            if not name or name in completed:
                raise ValueError(f"CSV {output_csv} có File_Name trống hoặc trùng: {name!r}")
            if not row["AI_Reason_Code"] or row["Transcript_Cleaned"].startswith("Lỗi:"):
                raise ValueError(f"CSV {output_csv} có dòng lỗi cũ ({name}); dùng output mới với --resume")
            completed.add(name)
    return completed


def append_review_or_error(error_csv: Path, file_name: str, error: Exception) -> None:
    """Keep a historical error/review log; missing success rows are retried on resume."""
    exists = error_csv.exists()
    with error_csv.open(
        "a" if exists else "x", encoding="utf-8" if exists else "utf-8-sig", newline=""
    ) as handle:
        writer = csv.writer(handle)
        if not exists:
            writer.writerow(ERROR_COLUMNS)
        writer.writerow([datetime.now().isoformat(timespec="seconds"), file_name, str(error)])


@dataclass
class DecisionTrace:
    handle: IO[str]
    name: str
    needs_review_fallback: bool = False
    summary_review_reason: str = ""

    def append_decision_trace(self, event: dict) -> None:
        if event.get("event") == "fallback" and event.get("requires_review"):
            self.needs_review_fallback = True
        if event.get("event") == "summary_review":
            self.summary_review_reason = event.get("reason") or "Summary có dữ kiện cốt lõi chưa xác minh."
        entry = {"time": datetime.now().isoformat(timespec="seconds"), "file_name": self.name, **event}
        self.handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.handle.flush()

    def review_note(self) -> str:
        if not (self.needs_review_fallback or self.summary_review_reason):
            return ""
        prefix = (
            "Nhãn tạm TRAO_DOI_THEM: lời từ chối chưa được xác minh. " if self.needs_review_fallback else ""
        )
        return prefix + (self.summary_review_reason or "Cần nghe lại quyết định cuối của ứng viên.")


@dataclass
class LabelFiles:
    labels: IO[str]
    trace: IO[str]
    errors: Path

    def write_row(self, row: list) -> None:
        csv.writer(self.labels).writerow(row)
        self.labels.flush()

    def write_analysis(self, name: str, transcript: str, analysis) -> None:
        # Human columns start empty. Resume never rewrites an existing row.
        self.write_row(
            [
                name,
                transcript,
                analysis.status_group,
                analysis.reason_code,
                analysis.call_decision,
                analysis.appointment_date,
                analysis.follow_up_days,
                analysis.summary,
                "",
                "",
            ]
        )


@contextmanager
def open_label_files(output: Path) -> Iterator[LabelFiles]:
    mode = "a" if output.exists() else "x"
    encoding = "utf-8" if mode == "a" else "utf-8-sig"
    errors = output.with_name(f"{output.stem}_error_log.csv")
    trace_path = output.with_name(f"{output.stem}_decision_trace.jsonl")
    with (
        output.open(mode, encoding=encoding, newline="") as labels,
        trace_path.open("a", encoding="utf-8") as trace,
    ):
        files = LabelFiles(labels, trace, errors)
        if mode == "x":
            files.write_row(COLUMNS)
        yield files
