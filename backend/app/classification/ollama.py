"""Ollama/OpenAI-compatible HTTP adapter. The caller owns classification policy."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial

import httpx

from app.analysis.contracts import ModelResponse
from app.analysis.errors import LLMProcessingError
from app.analysis.ports import Completion

logger = logging.getLogger(__name__)
OLLAMA_READ_TIMEOUT = 300.0


class OllamaUnavailable(LLMProcessingError):
    """Endpoint hoặc model Ollama chưa sẵn sàng để chạy batch."""


def translate_ollama_error(exc: httpx.RequestError) -> LLMProcessingError:
    detail = str(exc).strip() or "không có thông báo chi tiết"
    if isinstance(exc, httpx.ReadTimeout):
        return LLMProcessingError(f"Ollama quá thời gian chờ phản hồi (ReadTimeout tại {exc.request.url}).")
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return OllamaUnavailable(
            f"Không thể kết nối tới Ollama tại {exc.request.url} ({type(exc).__name__}): {detail}"
        )
    return LLMProcessingError(
        f"Request tới Ollama tại {exc.request.url} thất bại ({type(exc).__name__}): {detail}"
    )


@dataclass(frozen=True)
class OllamaReasoner:
    base_url: str
    model_name: str

    def probe_server(self) -> None:
        """Kiểm tra kết nối tới Ollama khi hệ thống startup"""
        logger.info(f"Đang kiểm tra kết nối tới Ollama tại: {self.base_url}")
        try:
            # Lấy status từ Ollama
            response = httpx.get(f"{self.base_url.replace('/v1', '')}/api/tags", timeout=5.0)
            if response.status_code == 200:
                logger.info(
                    f"Kết nối Ollama thành công. Các model có sẵn: {[m['name'] for m in response.json().get('models', [])]}"
                )
            else:
                logger.warning(f"Ollama phản hồi mã lỗi {response.status_code}")
        except Exception as e:
            logger.error(
                f"Không thể kết nối tới Ollama API: {e}. Vui lòng đảm bảo Ollama đang chạy ở cổng 11434."
            )

    def is_ready(self) -> bool:
        """Luôn trả về True vì Ollama chạy độc lập"""
        return True

    async def require_model(self) -> None:
        endpoint = f"{self.base_url.rstrip('/')}/models"
        model = self.model_name
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(endpoint)
                response.raise_for_status()
                models = {entry["id"] for entry in response.json()["data"]}
        except httpx.RequestError as exc:
            raise translate_ollama_error(exc) from exc
        except httpx.HTTPStatusError as exc:
            raise OllamaUnavailable(f"Ollama trả HTTP {exc.response.status_code} tại {endpoint}.") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise OllamaUnavailable(f"Danh sách model từ {endpoint} có cấu trúc không hợp lệ.") from exc
        default_tag = f"{model}:latest" if ":" not in model.rsplit("/", 1)[-1] else model
        if model not in models and default_tag not in models:
            raise OllamaUnavailable(f"Ollama đang chạy nhưng chưa có model {model} tại {endpoint}.")

    async def request_completion(self, client: httpx.AsyncClient, payload: dict) -> httpx.Response:
        endpoint = f"{self.base_url.rstrip('/')}/chat/completions"
        active_payload = payload
        response = await client.post(endpoint, json=active_payload)
        for response_format in ({"type": "json_object"}, None):
            if response.status_code not in (400, 422) or not any(
                marker in response.text.lower()
                for marker in ("json_schema", "json schema", "response_format", "response format")
            ):
                break
            fallback_payload = dict(active_payload)
            if response_format is None:
                fallback_payload.pop("response_format", None)
                logger.warning("Ollama không hỗ trợ JSON mode; thử lại bằng prompt JSON thuần.")
            else:
                fallback_payload["response_format"] = response_format
                logger.warning("Ollama không hỗ trợ JSON Schema; thử lại bằng JSON mode.")
            active_payload = fallback_payload
            response = await client.post(endpoint, json=active_payload)
        if response.status_code == 404:
            raise OllamaUnavailable(
                f"Ollama trả HTTP 404 tại {endpoint}. Kiểm tra endpoint và model {payload['model']}."
            )
        response.raise_for_status()
        return response

    @asynccontextmanager
    async def session(self) -> AsyncIterator[Completion]:
        try:
            timeout = httpx.Timeout(OLLAMA_READ_TIMEOUT, connect=5.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                yield partial(self.complete, client)
        except httpx.RequestError as exc:
            error = translate_ollama_error(exc)
            error.trace_outcome = "error"
            raise error from exc

    async def complete(self, client: httpx.AsyncClient, payload: dict) -> ModelResponse:
        response = await self.request_completion(client, payload)
        try:
            body = response.json()
            choice = body["choices"][0]
            message = choice["message"]
            if not isinstance(message, dict):
                raise TypeError("message không phải object")
        except (ValueError, LookupError, TypeError) as exc:
            raise LLMProcessingError("Ollama trả response thiếu choices[0].message hợp lệ.") from exc

        content = message.get("content")
        return ModelResponse(
            content=content if isinstance(content, str) else "",
            finish_reason=choice.get("finish_reason"),
            has_reasoning=bool(
                message.get("reasoning") or message.get("reasoning_content") or message.get("thinking")
            ),
            usage=body.get("usage") or {},
        )
