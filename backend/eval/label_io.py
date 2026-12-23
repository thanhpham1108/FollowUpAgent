"""Read CSV, XLSX, and decision logs without initializing models or an API."""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

HUMAN_COLUMNS = {
    "reason": ("Human_Reason_Code (chọn)", "Human_Reason_Code (Điền tay)", "Human_Reason_Code"),
    "review": ("Review Flag (chọn nếu cần)", "Review Flag", "Review_Flag"),
}
AI_COLUMNS = {
    "reason": ("AI_Reason_Code",),
    "action": ("AI_Call_Decision",),
    "transcript": ("Transcript_Cleaned",),
}
REFERENCE_COLUMNS = {"reason": AI_COLUMNS["reason"], "review": ("Review_Status",)}


def cell_text(value: object) -> str:
    return "" if value is None else str(value).strip()


def read_label_rows(path: Path, rows: Iterable, columns: dict) -> dict[str, dict[str, str]]:
    """Find the header below any Excel title rows and index records by exact filename."""
    rows = iter(rows)
    for header_line, row in enumerate(rows, start=1):
        header = [cell_text(value) for value in row]
        if "File_Name" in header:
            break
    else:
        raise ValueError(f"{path}: thiếu cột File_Name")

    indexes = {"name": header.index("File_Name")}
    for key, aliases in columns.items():
        matches = [index for index, value in enumerate(header) if value in aliases]
        if len(matches) > 1:
            raise ValueError(f"{path}: có nhiều cột khớp với {aliases[0]}")
        if matches:
            indexes[key] = matches[0]
    if "reason" not in indexes:
        raise ValueError(f"{path}: thiếu cột {columns['reason'][0]}")
    if header.count("File_Name") > 1:
        raise ValueError(f"{path}: trùng cột File_Name")

    records = {}
    for line, row in enumerate(rows, start=header_line + 1):
        values = {key: cell_text(row[index]) if index < len(row) else "" for key, index in indexes.items()}
        name = values.pop("name")
        if not name:
            if any(values.values()):
                raise ValueError(f"{path}:{line}: dòng kết quả thiếu File_Name")
            continue
        if name in records:
            raise ValueError(f"{path}:{line}: File_Name bị trùng: {name}")
        records[name] = values
    return records


def read_labels(path: Path, columns: dict) -> dict[str, dict[str, str]]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return read_label_rows(path, csv.reader(handle, strict=True), columns)
    if path.suffix.lower() != ".xlsx":
        raise ValueError(f"{path}: chỉ nhận file .csv hoặc .xlsx")
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ValueError("Cần openpyxl để đọc Excel: python -m pip install openpyxl") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook["Labeling"] if "Labeling" in workbook.sheetnames else workbook.worksheets[0]
        return read_label_rows(path, sheet.iter_rows(values_only=True), columns)
    finally:
        workbook.close()


def read_latest_outcomes(path: Path | None) -> dict[str, dict]:
    """Keep the last outcome per file. Earlier retries may have failed."""
    outcomes = {}
    if path is not None:
        with path.open(encoding="utf-8-sig") as handle:
            for number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError as exc:
                    raise ValueError(f"{path}:{number}: JSONL không hợp lệ") from exc
                if not isinstance(event, dict) or not isinstance(event.get("file_name"), str):
                    raise ValueError(f"{path}:{number}: event thiếu file_name")
                if event.get("event") == "batch_error" or (
                    event.get("event") == "final" and event.get("outcome") == "accepted"
                ):
                    outcomes[event["file_name"]] = event
    return outcomes


def read_errors(path: Path | None) -> dict[str, str]:
    errors = {}
    if path is not None:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            if not {"File_Name", "Error"}.issubset(reader.fieldnames or ()):
                raise ValueError(f"{path}: cần hai cột File_Name và Error")
            for row in reader:
                errors[cell_text(row["File_Name"])] = cell_text(row["Error"])
    return errors


def write_csv(path: Path, header: Iterable, rows: Iterable) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def write_confusion(path: Path, labels: Iterable, matrix: Counter, row_header: str) -> None:
    labels = tuple(labels)
    write_csv(
        path,
        (row_header, *labels),
        ((actual, *(matrix[actual, predicted] for predicted in labels)) for actual in labels),
    )


def find_sidecar(path: Path | None, ai_csv: Path, suffix: str) -> Path | None:
    if path is not None:
        return path
    default = ai_csv.with_name(ai_csv.stem + suffix)
    return default if default.is_file() else None
