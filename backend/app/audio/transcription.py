"""Own a downloaded file until the single concurrent STT operation finishes."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TypeVar

from app.analysis.contracts import RawTranscript, Transcript
from app.audio.normalizer import normalize_transcript

logger = logging.getLogger(__name__)
_stt_semaphore = asyncio.Semaphore(1)
T = TypeVar("T")


def normalized_transcript(raw: RawTranscript) -> Transcript:
    return Transcript(
        text=normalize_transcript(raw.text),
        language=raw.language,
        duration_seconds=raw.duration_seconds,
        segments=raw.segments,
    )


async def transcribe_remote_recording(
    audio_url: str,
    task_id: str,
    *,
    download: Callable[[str, str], Awaitable[Path]],
    transcribe: Callable[[Path], T],
) -> T:
    path = await download(audio_url, task_id)
    try:
        async with _stt_semaphore:
            logger.info("Bắt đầu STT cho %s", task_id)
            return await asyncio.to_thread(transcribe, path)
    finally:
        path.unlink(missing_ok=True)
