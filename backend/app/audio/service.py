"""Compatibility entry points for callers using the string/dictionary API."""

from pathlib import Path

from app.analysis.errors import AudioDownloadError as AudioDownloadError
from app.analysis.errors import AudioValidationError as AudioValidationError
from app.audio.download import download_recording as download_audio
from app.audio.phowhisper import default_transcriber, transcribe_raw
from app.audio.phowhisper import select_inference_device as determine_device
from app.audio.transcription import normalized_transcript, transcribe_remote_recording

__all__ = [
    "AudioDownloadError",
    "AudioValidationError",
    "determine_device",
    "download_audio",
    "get_whisper_model",
    "speech_to_text",
    "transcribe_audio",
]

get_whisper_model = default_transcriber.load_if_needed


def transcribe_audio(file_path: Path) -> dict:
    raw = transcribe_raw(file_path, model_loader=get_whisper_model)
    return normalized_transcript(raw).as_metadata()


async def speech_to_text(audio_url: str, task_id: str, *, return_metadata: bool = False) -> str | dict:
    result = await transcribe_remote_recording(
        audio_url,
        task_id,
        download=download_audio,
        transcribe=transcribe_audio,
    )
    return result if return_metadata else result["text"]
