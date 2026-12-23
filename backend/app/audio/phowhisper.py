"""Load one PhoWhisper pipeline lazily per process, with the v1 CUDA fallback."""

import logging
import threading
import wave
from pathlib import Path

from app.analysis.contracts import RawTranscript
from app.core.config import settings

logger = logging.getLogger(__name__)


def select_inference_device() -> str:
    import torch

    if torch.cuda.is_available():
        try:
            test_tensor = torch.zeros(1, device="cuda:0")
            _ = test_tensor + 1
            return "cuda:0"
        except Exception as e:
            logger.warning(f"GPU found but incompatible ({e}). Falling back to CPU.")
    return "cpu"


class PhoWhisperTranscriber:
    """Share a lazily initialized model and its load lock across v1 tasks."""

    def __init__(self, model_name: str):
        self.model_name = model_name
        self._model = None
        self._model_lock = threading.Lock()

    def _build_pipeline(self, device: str):
        from transformers import pipeline

        return pipeline(
            "automatic-speech-recognition",
            model=self.model_name,
            device=device,
            chunk_length_s=30,
            return_timestamps=True,
        )

    def load_if_needed(self):
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is None:
                device = select_inference_device()
                try:
                    self._model = self._build_pipeline(device)
                except Exception:
                    if device == "cpu":
                        raise
                    logger.warning("Nạp PhoWhisper trên %s thất bại. Thử lại trên CPU.", device)
                    self._model = self._build_pipeline("cpu")
        return self._model

    def transcribe_recording(self, file_path: Path) -> RawTranscript:
        return transcribe_raw(file_path, model_loader=self.load_if_needed)


def transcribe_raw(file_path: Path, *, model_loader) -> RawTranscript:
    """Decode the whole recording once, keeping PhoWhisper timestamps untouched."""
    model = model_loader()
    str_path = str(file_path.resolve())
    try:
        with wave.open(str_path, "rb") as wav:
            duration_seconds = wav.getnframes() / wav.getframerate()
    except (OSError, wave.Error):
        duration_seconds = None

    result = model(str_path, generate_kwargs={"no_repeat_ngram_size": 3, "repetition_penalty": 1.1})
    raw_text = result.get("text", "").strip()
    return RawTranscript(
        text=raw_text,
        duration_seconds=duration_seconds,
        segments=result.get("chunks", []),
    )


default_transcriber = PhoWhisperTranscriber(settings.PHOWHISPER_MODEL)
