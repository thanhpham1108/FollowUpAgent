import asyncio
from pathlib import Path

import pytest

from app.analysis.errors import AudioDownloadError, AudioValidationError
from app.audio import download as download_module
from app.core.config import settings


class _FakeStreamResponse:
    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = chunks or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def aiter_bytes(self, chunk_size: int = 8192):
        for chunk in self._chunks:
            yield chunk


def _make_fake_client(response: _FakeStreamResponse, calls: list[dict]):
    class _FakeAsyncClient:
        def __init__(self, timeout=None) -> None:
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method: str, url: str):
            calls.append({"method": method, "url": url, "timeout": self.timeout})
            return response

    return _FakeAsyncClient


def test_rejects_disallowed_extension_before_network(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "AUDIO_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ALLOWED_AUDIO_EXTENSIONS", "wav,mp3")
    monkeypatch.setattr(
        download_module.httpx,
        "AsyncClient",
        _make_fake_client(_FakeStreamResponse(200), calls),
    )

    with pytest.raises(AudioValidationError):
        asyncio.run(
            download_module.download_audio(
                "https://crm.example.invalid/files/recording.exe?sig=1",
                "TASK-EXT",
            )
        )

    assert calls == []
    assert list(tmp_path.iterdir()) == []


def test_mixed_case_extension_with_query_returns_expected_filename_and_content(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    payload = b"RIFF-synthetic-audio-bytes"
    monkeypatch.setattr(settings, "AUDIO_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ALLOWED_AUDIO_EXTENSIONS", "wav,mp3")
    monkeypatch.setattr(settings, "MAX_AUDIO_SIZE_MB", 1)
    monkeypatch.setattr(
        download_module.httpx,
        "AsyncClient",
        _make_fake_client(
            _FakeStreamResponse(
                status_code=200,
                headers={"Content-Length": str(len(payload))},
                chunks=[payload],
            ),
            calls,
        ),
    )

    result = asyncio.run(
        download_module.download_audio(
            "https://crm.example.invalid/audio/Call_01.WAV?token=abc&v=2",
            "TASK-OK",
        )
    )

    expected = tmp_path / "TASK-OK_Call_01.WAV"
    assert result == expected
    assert expected.read_bytes() == payload
    assert calls == [
        {
            "method": "GET",
            "url": "https://crm.example.invalid/audio/Call_01.WAV?token=abc&v=2",
            "timeout": 60,
        }
    ]


def test_non_200_status_raises_audio_download_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "AUDIO_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ALLOWED_AUDIO_EXTENSIONS", "wav,mp3")
    monkeypatch.setattr(
        download_module.httpx,
        "AsyncClient",
        _make_fake_client(_FakeStreamResponse(status_code=404), calls),
    )

    with pytest.raises(AudioDownloadError, match="404"):
        asyncio.run(
            download_module.download_audio(
                "https://crm.example.invalid/audio/missing.wav",
                "TASK-404",
            )
        )

    assert len(calls) == 1
    assert list(tmp_path.iterdir()) == []


def test_oversized_content_length_header_raises_validation_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "AUDIO_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ALLOWED_AUDIO_EXTENSIONS", "wav,mp3")
    monkeypatch.setattr(settings, "MAX_AUDIO_SIZE_MB", 1)
    too_large = (1 * 1024 * 1024) + 1
    monkeypatch.setattr(
        download_module.httpx,
        "AsyncClient",
        _make_fake_client(
            _FakeStreamResponse(
                status_code=200,
                headers={"Content-Length": str(too_large)},
                chunks=[b"should-not-be-written"],
            ),
            calls,
        ),
    )

    with pytest.raises(AudioValidationError):
        asyncio.run(
            download_module.download_audio(
                "https://crm.example.invalid/audio/big.wav",
                "TASK-BIG",
            )
        )

    assert len(calls) == 1
    assert list(tmp_path.iterdir()) == []


def test_streamed_overflow_without_content_length_leaves_no_partial_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(settings, "AUDIO_DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "ALLOWED_AUDIO_EXTENSIONS", "wav,mp3")
    monkeypatch.setattr(settings, "MAX_AUDIO_SIZE_MB", 1)
    half_mb = 512 * 1024
    monkeypatch.setattr(
        download_module.httpx,
        "AsyncClient",
        _make_fake_client(
            _FakeStreamResponse(
                status_code=200,
                headers={},
                chunks=[b"a" * half_mb, b"b" * half_mb, b"c"],
            ),
            calls,
        ),
    )

    with pytest.raises(AudioValidationError):
        asyncio.run(
            download_module.download_audio(
                "https://crm.example.invalid/audio/stream.wav",
                "TASK-OVF",
            )
        )

    assert len(calls) == 1
    assert list(tmp_path.iterdir()) == []
