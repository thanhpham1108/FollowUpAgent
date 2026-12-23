import csv
from pathlib import Path

import pytest

from eval.label_io import HUMAN_COLUMNS, REFERENCE_COLUMNS, read_labels
from eval.metrics import score_call_decisions
from training.reporting import report_predictions


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerows(rows)


def test_read_labels_finds_header_below_title_rows(tmp_path: Path) -> None:
    csv_path = tmp_path / "labels.csv"
    _write_csv(
        csv_path,
        [
            ["Export Report", "2026-05-01"],
            ["File_Name", "Human_Reason_Code", "Review Flag"],
            ["call_1.wav", "HEN_PHONG_VAN", ""],
            ["call_2.wav", "TU_CHOI_LUON", "Can nghe lai"],
        ],
    )

    records = read_labels(csv_path, HUMAN_COLUMNS)

    assert records == {
        "call_1.wav": {"reason": "HEN_PHONG_VAN", "review": ""},
        "call_2.wav": {"reason": "TU_CHOI_LUON", "review": "Can nghe lai"},
    }


def test_read_labels_rejects_duplicate_filenames_in_csv(tmp_path: Path) -> None:
    csv_path = tmp_path / "dup.csv"
    _write_csv(
        csv_path,
        [
            ["File_Name", "AI_Reason_Code", "Review_Status"],
            ["dup.wav", "DI_LAM", "LABELED"],
            ["dup.wav", "HEN_XA", "LABELED"],
        ],
    )

    with pytest.raises(ValueError, match="File_Name bị trùng"):
        read_labels(csv_path, REFERENCE_COLUMNS)


def test_read_labels_reads_optional_openpyxl_labeling_sheet(tmp_path: Path) -> None:
    openpyxl = pytest.importorskip("openpyxl")

    xlsx_path = tmp_path / "labels.xlsx"
    workbook = openpyxl.Workbook()
    first = workbook.active
    first.title = "Notes"
    first.append(["Ignore me"])
    sheet = workbook.create_sheet("Labeling")
    sheet.append(["Title Row"])
    sheet.append(["File_Name", "AI_Reason_Code", "Review_Status"])
    sheet.append(["call_x.wav", "KHACH_BAN", "NEEDS_REVIEW"])
    workbook.save(xlsx_path)
    workbook.close()

    records = read_labels(xlsx_path, REFERENCE_COLUMNS)

    assert records == {
        "call_x.wav": {"reason": "KHACH_BAN", "review": "NEEDS_REVIEW"},
    }


def test_score_call_decisions_reference_vs_human_review_flags_and_keys() -> None:
    references = {
        "a.wav": {"reason": "DI_LAM", "review": "LABELED"},
        "b.wav": {"reason": "HEN_PHONG_VAN", "review": "NEEDS_REVIEW"},
    }
    predictions = {
        "a.wav": {"reason": "DI_LAM"},
        "b.wav": {"reason": "HEN_PHONG_VAN"},
    }

    ref_report, _, _, ref_cases = score_call_decisions(
        references, predictions, {}, {}, reference_key="reference"
    )
    human_report, _, _, human_cases = score_call_decisions(
        references, predictions, {}, {}, reference_key="human"
    )

    assert ref_report["files"]["reference_total"] == 2
    assert ref_report["files"]["reference_labeled"] == 2
    assert ref_report["review"]["reference_flagged"] == 1
    assert any("reference_review_flag" in case[-1] for case in ref_cases)

    assert human_report["files"]["human_total"] == 2
    assert human_report["files"]["human_labeled"] == 2
    # In human mode, any non-empty review string ("LABELED" and "NEEDS_REVIEW") counts as flagged.
    assert human_report["review"]["human_flagged"] == 2
    assert len([case for case in human_cases if "human_review_flag" in case[-1]]) == 2


def test_score_call_decisions_denominators_missing_invalid_and_mismatches() -> None:
    references = {
        "ok.wav": {"reason": "HEN_PHONG_VAN", "review": ""},
        "reason_bad.wav": {"reason": "CUOC_GOI_RONG", "review": ""},
        "action_bad.wav": {"reason": "HEN_XA", "review": ""},
        "invalid.wav": {"reason": "DI_LAM", "review": ""},
        "missing.wav": {"reason": "KHACH_BAN", "review": ""},
        "unlabeled.wav": {"reason": "", "review": ""},
    }
    predictions = {
        "ok.wav": {"reason": "HEN_PHONG_VAN"},
        # Same action group (CALL_BACK) but different reason_code
        "reason_bad.wav": {"reason": "LOI_AM_THANH"},
        # Wrong action mapping -> NO_CALL on a non-NO_CALL reference
        "action_bad.wav": {"reason": "TU_CHOI_LUON"},
        # Unknown reason code -> invalid
        "invalid.wav": {"reason": "NOT_A_REASON"},
        # Extra file outside reference list
        "extra.wav": {"reason": "DI_LAM"},
    }

    report, _, _, cases = score_call_decisions(references, predictions, {}, {}, reference_key="human")
    by_name = {row[0]: row for row in cases}

    assert report["files"]["human_total"] == 6
    assert report["files"]["human_labeled"] == 5
    assert report["files"]["human_unlabeled"] == 1
    assert report["files"]["ai_outside_human_file_list"] == ["extra.wav"]
    assert report["files"]["ai_on_labeled_files"]["scored"] == 3
    assert report["files"]["ai_on_labeled_files"]["invalid"] == 1
    assert report["files"]["ai_on_labeled_files"]["missing"] == 1
    assert report["coverage"] == pytest.approx(3 / 5)
    assert report["reason_correct"] == 1
    assert report["reason_accuracy"] == pytest.approx(1 / 3)
    assert report["action_correct"] == 2
    assert report["action_accuracy"] == pytest.approx(2 / 3)
    assert report["incorrect_no_call"]["count"] == 1
    assert report["incorrect_no_call"]["tu_choi_luon_count"] == 1
    assert "reason_mismatch" in by_name["reason_bad.wav"][-1]
    assert "action_mismatch" in by_name["action_bad.wav"][-1]
    assert "incorrect_no_call" in by_name["action_bad.wav"][-1]
    assert "ai_invalid" in by_name["invalid.wav"][-1]
    assert "ai_missing" in by_name["missing.wav"][-1]


def test_report_predictions_writes_csv_and_computes_all_row_metrics(
    tmp_path: Path,
) -> None:
    rows = [
        {"name": "c1.wav", "reason": "DI_LAM"},
        {"name": "c2.wav", "reason": "HEN_XA"},
    ]
    predictions = {
        "c1.wav": {"reason": "DI_LAM", "action": "FOLLOW_UP"},
        "c2.wav": {"reason": "BAD_CODE", "action": "INVALID"},
    }
    out_csv = tmp_path / "preds.csv"

    metrics = report_predictions(out_csv, rows, predictions)

    assert out_csv.is_file()
    assert metrics["reason_accuracy_all"] == pytest.approx(0.5)
    assert metrics["per_reason_all"]["DI_LAM"]["support"] == 1
    assert metrics["per_reason_all"]["HEN_XA"]["recall"] == 0.0
