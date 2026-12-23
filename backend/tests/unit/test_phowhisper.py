"""Keep stereo calls on the original one-pass PhoWhisper path."""

import wave

from app.audio import service as audio_service


def test_stereo_recording_is_transcribed_once_as_original_file(tmp_path, monkeypatch):
    source = tmp_path / "call.wav"
    with wave.open(str(source), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x01\x00\xff\xff" * (8000 * 2))

    calls = []
    chunks = [{"text": "Mai anh ra", "timestamp": (1.0, 2.0)}]

    def fake_asr(path, generate_kwargs):
        calls.append(path)
        return {"text": "Mai anh ra", "chunks": chunks}

    monkeypatch.setattr(audio_service, "get_whisper_model", lambda: fake_asr)
    result = audio_service.transcribe_audio(source)

    assert calls == [str(source.resolve())]
    assert result["text"] == "Mai anh ra"
    assert result["segments"] == chunks
    assert result["duration_seconds"] == 2.0


def test_one_loaded_pipeline_and_cpu_fallback_per_transcriber(monkeypatch):
    import sys
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from app.audio import phowhisper

    calls = []
    model = object()

    def load(task, **kwargs):
        assert task == "automatic-speech-recognition"
        calls.append(kwargs)
        if kwargs["device"] != "cpu":
            raise RuntimeError("unavailable device")
        return model

    monkeypatch.setattr(phowhisper, "select_inference_device", lambda: "cuda:0")
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(pipeline=load))
    recognizer = phowhisper.PhoWhisperTranscriber("synthetic")
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: recognizer.load_if_needed(), range(10)))

    assert all(result is model for result in results)
    assert calls == [
        {"model": "synthetic", "chunk_length_s": 30, "return_timestamps": True, "device": device}
        for device in ("cuda:0", "cpu")
    ]
