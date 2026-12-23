def build_hr_success_payload(task_id: str, ssn: str, result: dict) -> dict:
    """Build the legacy HR v1 webhook payload for a completed analysis."""
    return {
        "task_id": task_id,
        "ssn": ssn,
        "status": "completed",
        "result": result,
    }


def build_hr_failure_payload(task_id: str, ssn: str, error: str) -> dict:
    """Build the legacy HR v1 webhook payload for a failed analysis."""
    return {
        "task_id": task_id,
        "ssn": ssn,
        "status": "failed",
        "error": error,
    }
