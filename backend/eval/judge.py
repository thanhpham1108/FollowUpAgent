"""Compatibility surface for existing judge imports."""

from eval.ollama_judge import (
    JUDGE_MODEL_NAME,
    OLLAMA_BASE_URL,
    llm_judge,
)
from eval.ollama_judge import OllamaJudge as LLMJudge
from eval.ollama_judge import parse_judge_response as _safe_parse_json

__all__ = ["JUDGE_MODEL_NAME", "OLLAMA_BASE_URL", "LLMJudge", "llm_judge", "_safe_parse_json"]
