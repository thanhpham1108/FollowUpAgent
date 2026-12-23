"""Pure matching, confusion matrices, review counts and coverage."""

from __future__ import annotations

from collections import Counter

from app.classification.codes import GROUP_CALL_DECISION, REASON_CODE_GROUP, CallDecision

ACTION_BY_REASON = {code.value: GROUP_CALL_DECISION[group] for code, group in REASON_CODE_GROUP.items()}
ACTIONS = tuple(action.value for action in CallDecision)


def review_signal(trace: dict, error: str, valid: bool) -> bool | None:
    if trace.get("outcome") == "accepted" and valid:
        signal = trace.get("requires_review")
        if isinstance(signal, bool):
            return signal
    if not valid and trace.get("event") == "batch_error":
        return trace.get("outcome") == "needs_review"
    if "cần nghe lại" in error.casefold():
        return True
    return None


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def reason_scores(matrix: Counter) -> dict:
    scores = {}
    for reason in ACTION_BY_REASON:
        tp = matrix[reason, reason]
        support = sum(matrix[reason, predicted] for predicted in ACTION_BY_REASON)
        predicted_count = sum(matrix[actual, reason] for actual in ACTION_BY_REASON)
        scores[reason] = {
            "support": support,
            "predicted": predicted_count,
            "correct": tp,
            "precision": ratio(tp, predicted_count),
            "recall": ratio(tp, support),
            "f1": ratio(2 * tp, support + predicted_count),
        }
    return scores


def score_call_decisions(
    references: dict, predictions: dict, traces: dict, errors: dict, *, reference_key: str = "human"
):
    counts: Counter[str] = Counter()
    outcomes: Counter[str] = Counter()
    reason_matrix: Counter[tuple[str, str]] = Counter()
    action_matrix: Counter[tuple[str, str]] = Counter()
    cases = []
    model_reference = reference_key == "reference"
    for name, reference in references.items():
        reference_reason = reference["reason"]
        reference_action = ACTION_BY_REASON.get(reference_reason, "")
        if reference_reason and not reference_action:
            raise ValueError(f"{name}: nhãn tham chiếu ngoài taxonomy: {reference_reason}")
        reference_review = reference.get("review", "")
        reference_flagged = reference_review == "NEEDS_REVIEW" if model_reference else bool(reference_review)

        prediction = predictions.get(name, {})
        ai_reason = prediction.get("reason", "")
        expected_ai_action = ACTION_BY_REASON.get(ai_reason, "")
        ai_action = prediction.get("action", expected_ai_action)
        valid = bool(expected_ai_action and ai_action in ACTIONS)
        trace = traces.get(name, {})
        error = errors.get(name, "")
        review = review_signal(trace, error, valid)

        if valid:
            outcome = "scored"
        elif review:
            outcome = "needs_review"
        elif (
            trace.get("event") == "batch_error"
            or error
            or prediction.get("transcript", "").startswith("Lỗi:")
        ):
            outcome = "error"
        else:
            outcome = "invalid" if prediction else "missing"

        issues = []
        if outcome != "scored":
            issues.append(f"ai_{outcome}")
        if review:
            issues.append("ai_needs_review")
        if reference_flagged:
            issues.append(f"{reference_key}_review_flag")
        if valid and ai_action != expected_ai_action:
            issues.append("ai_action_mapping_mismatch")

        if reference_reason:
            counts["labeled"] += 1
            counts["review_flagged"] += review is True
            counts["review_status_known"] += review is not None
            counts["reference_review_flagged"] += reference_flagged
            outcomes[outcome] += 1
            if reference_action != CallDecision.NO_CALL.value:
                counts["reference_non_no_call"] += 1
            if valid:
                reason_matrix[reference_reason, ai_reason] += 1
                action_matrix[reference_action, ai_action] += 1
                if ai_reason != reference_reason:
                    issues.append("reason_mismatch")
                if ai_action != reference_action:
                    issues.append("action_mismatch")
                if reference_action != CallDecision.NO_CALL.value:
                    counts["scored_non_no_call"] += 1
                    if ai_action == CallDecision.NO_CALL.value:
                        issues.append("incorrect_no_call")
                        counts["incorrect_no_call"] += 1
                        counts["incorrect_no_call_tu_choi_luon"] += ai_reason == "TU_CHOI_LUON"
                counts["action_mapping_mismatches"] += ai_action != expected_ai_action

        if issues and (reference_reason or prediction or trace or error or reference_review):
            cases.append(
                (
                    name,
                    reference_reason,
                    reference_action,
                    ai_reason,
                    ai_action,
                    outcome,
                    "" if review is None else str(review).lower(),
                    reference_review,
                    "|".join(issues),
                )
            )

    labeled, scored = counts["labeled"], outcomes["scored"]
    per_reason = reason_scores(reason_matrix)
    f1s = [item["f1"] for item in per_reason.values() if item["f1"] is not None]
    action_correct = sum(action_matrix[action, action] for action in ACTIONS)
    reason_correct = sum(reason_matrix[reason, reason] for reason in ACTION_BY_REASON)
    report = {
        "files": {
            f"{reference_key}_total": len(references),
            f"{reference_key}_labeled": labeled,
            f"{reference_key}_unlabeled": len(references) - labeled,
            "ai_total": len(predictions),
            f"ai_outside_{reference_key}_file_list": sorted(predictions.keys() - references.keys()),
            "ai_on_labeled_files": dict.fromkeys(("scored", "needs_review", "error", "invalid", "missing"), 0)
            | dict(outcomes),
        },
        "coverage": ratio(scored, labeled),
        "action_correct": action_correct,
        "action_accuracy": ratio(action_correct, scored),
        "reason_correct": reason_correct,
        "reason_accuracy": ratio(reason_correct, scored),
        "reason_macro_f1": ratio(sum(f1s), len(f1s)),
        "incorrect_no_call": {
            "count": counts["incorrect_no_call"],
            "tu_choi_luon_count": counts["incorrect_no_call_tu_choi_luon"],
            f"{reference_key}_non_no_call": counts["reference_non_no_call"],
            "scored_non_no_call": counts["scored_non_no_call"],
            "observed_rate_among_all_labeled_non_no_call": ratio(
                counts["incorrect_no_call"], counts["reference_non_no_call"]
            ),
            "rate_among_scored_non_no_call": ratio(counts["incorrect_no_call"], counts["scored_non_no_call"]),
        },
        "review": {
            "ai_flagged": counts["review_flagged"],
            "ai_status_known": counts["review_status_known"],
            "ai_status_unknown": labeled - counts["review_status_known"],
            "ai_flagged_rate_among_known": ratio(counts["review_flagged"], counts["review_status_known"]),
            f"{reference_key}_flagged": counts["reference_review_flagged"],
        },
        "action_mapping_mismatches": counts["action_mapping_mismatches"],
        "per_reason": per_reason,
    }
    return report, reason_matrix, action_matrix, cases
