#!/usr/bin/env python3
# -------------------------------------------------------
# scripts/load_test.py
# Kịch bản Load Test — Bắn nhiều request đồng thời vào API
# -------------------------------------------------------
# Sử dụng:
#   python backend/scripts/load_test.py --url http://localhost:18000 --audio-url http://localhost:8001/test.wav --count 5
#
# Hoặc dùng nhiều file audio khác nhau:
#   python backend/scripts/load_test.py --url http://localhost:18000 --audio-urls urls.txt --count 10
#
# File urls.txt chứa mỗi dòng 1 URL audio.
# -------------------------------------------------------
import asyncio
import sys
from pathlib import Path

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from perf.submit_batch import main
from perf.submit_batch import poll_task_status as poll_task_status
from perf.submit_batch import submit_analysis_request as send_request

__all__ = ["main", "poll_task_status", "send_request"]


if __name__ == "__main__":
    asyncio.run(main())
