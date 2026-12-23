import asyncio

import httpx
from fastapi import FastAPI

from app.analysis.errors import AudioValidationError
from app.core.exceptions import AudioValidationError as LegacyAudioValidationError
from app.core.exceptions import register_exception_handlers


def test_v1_error_mapper_preserves_existing_exception_and_payload() -> None:
    assert AudioValidationError is LegacyAudioValidationError
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/demo")
    def fail_validation() -> None:
        raise LegacyAudioValidationError("Invalid recording.")

    async def request_demo() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get("/demo")

    response = asyncio.run(request_demo())

    assert response.status_code == 422
    assert response.json() == {
        "error_code": "AUDIO_VALIDATION_ERROR",
        "message": "Invalid recording.",
        "path": "/demo",
    }
