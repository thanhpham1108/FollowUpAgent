"""Independent evaluation model. Its request format is distinct from HR inference."""

import json
import logging
import os
from typing import Optional

import httpx

from app.classification.model_output import parse_model_json as parse_judge_response
from eval.judge_prompt import JUDGE_SYSTEM_PROMPT, JUDGE_USER_PROMPT_TEMPLATE

logger = logging.getLogger(__name__)
OLLAMA_BASE_URL = os.getenv(
    "JUDGE_OLLAMA_BASE_URL", os.getenv("OLLAMA_API_BASE_URL", "http://localhost:11434/v1")
)
JUDGE_MODEL_NAME = os.getenv("JUDGE_MODEL_NAME", "llama3.1")


class OllamaJudge:
    """
    Gọi llama3.1 qua Ollama để chấm điểm kết quả của Qwen2.5.
    Trả về JudgeScore gồm hallucination_score, logic_score, critique.
    """

    def __init__(
        self,
        base_url: str = OLLAMA_BASE_URL,
        model_name: str = JUDGE_MODEL_NAME,
        timeout: float = 180.0,
    ):
        self.base_url = base_url
        self.model_name = model_name
        self.timeout = timeout

    def is_judge_available(self) -> bool:
        """Kiểm tra xem Ollama có đang chạy và có model judge không."""
        try:
            resp = httpx.get(f"{self.base_url.replace('/v1', '')}/api/tags", timeout=5.0)
            if resp.status_code != 200:
                return False
            available_models = [m["name"] for m in resp.json().get("models", [])]
            is_available = any(self.model_name in m for m in available_models)
            if not is_available:
                logger.error(
                    f"[Judge] Model '{self.model_name}' chưa được pull về Ollama. "
                    f"Chạy: ollama pull {self.model_name}"
                )
            return is_available
        except Exception as e:
            logger.error(f"[Judge] Không kết nối được Ollama: {e}")
            return False

    def score_analysis(
        self,
        transcript: str,
        ai_output: dict,
    ) -> Optional[dict]:
        """
        Chấm điểm 1 sample.

        Args:
            transcript: Đoạn hội thoại gốc.
            ai_output: Output JSON dict của Qwen2.5 (AnalysisResult.model_dump()).

        Returns:
            dict với keys: hallucination_score, logic_score, critique
            hoặc None nếu Judge lỗi.
        """
        user_prompt = JUDGE_USER_PROMPT_TEMPLATE.format(
            transcript=transcript,
            ai_output=json.dumps(ai_output, ensure_ascii=False, indent=2),
        )

        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "max_tokens": 800,
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(f"{self.base_url}/chat/completions", json=payload)
                response.raise_for_status()
                raw_text = response.json()["choices"][0]["message"]["content"]

            parsed = parse_judge_response(raw_text)
            if not parsed:
                logger.error(f"[Judge] Không parse được response. Raw: {raw_text[:300]}")
                return None

            # Validate các trường bắt buộc
            required_keys = {"hallucination_score", "logic_score", "critique"}
            if not required_keys.issubset(parsed.keys()):
                logger.error(f"[Judge] Thiếu trường trong response: {parsed}")
                return None

            return {
                "hallucination_score": int(parsed["hallucination_score"]),
                "logic_score": int(parsed["logic_score"]),
                "critique": str(parsed["critique"]),
            }

        except httpx.RequestError as e:
            logger.error(f"[Judge] Lỗi kết nối Ollama: {e}")
            return None
        except Exception as e:
            logger.error(f"[Judge] Lỗi không xác định: {e}")
            return None

    check_availability = is_judge_available
    evaluate = score_analysis


llm_judge = OllamaJudge()
