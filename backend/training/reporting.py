"""Report both valid-response metrics and accuracy across all test rows."""

import json
from collections import Counter

from app.classification.codes import REASON_CODE_GROUP
from eval.label_io import write_csv
from eval.metrics import score_call_decisions


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def report_predictions(path, rows, predictions):
    references = {row["name"]: {"reason": row["reason"]} for row in rows}
    metrics, _, _, _ = score_call_decisions(references, predictions, {}, {}, reference_key="reference")
    metrics["reason_accuracy_all"] = metrics["reason_correct"] / len(rows)
    metrics["status_group_accuracy_all"] = metrics["action_correct"] / len(rows)
    # Use the same gold-supported classes for both models. Invalid outputs count as misses.
    support = Counter(row["reason"] for row in rows)
    by_reason = {}
    for reason, total in sorted(support.items()):
        scored = metrics["per_reason"][reason]
        by_reason[reason] = {
            **scored,
            "support": total,
            "recall": scored["correct"] / total,
            "f1": 2 * scored["correct"] / (total + scored["predicted"]),
        }
    metrics["per_reason_all"] = by_reason
    metrics["reason_macro_f1_all"] = sum(item["f1"] for item in by_reason.values()) / len(by_reason)
    write_csv(
        path,
        ("File_Name", "AI_Reason_Code", "AI_Status_Group", "AI_Call_Decision"),
        (
            (name, pred["reason"], REASON_CODE_GROUP.get(pred["reason"], ""), pred["action"])
            for name, pred in predictions.items()
        ),
    )
    return metrics
