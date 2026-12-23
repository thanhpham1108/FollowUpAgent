"""Offline Gipformer recognizer. Only decoding needs the optional model SDKs."""

import re

MODEL_ID = "g-group-ai-lab/gipformer-68M-rnnt"
MODEL_REVISION = "318322b009200f8e77a3751fa64638e5cc85a7dc"
WINDOW_SECONDS = 20
MIN_WINDOW_MILLISECONDS = 250
LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[ .-]?){8,}\d(?!\d)")


def create_recognizer(threads):
    import sherpa_onnx
    from huggingface_hub import hf_hub_download

    files = {
        "encoder": "encoder.onnx",
        "decoder": "decoder.onnx",
        "joiner": "joiner.onnx",
        "tokens": "tokens.txt",
    }
    paths = {
        key: hf_hub_download(MODEL_ID, filename, revision=MODEL_REVISION) for key, filename in files.items()
    }
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        **paths,
        sample_rate=16000,
        feature_dim=80,
        num_threads=threads,
        decoding_method="modified_beam_search",
    )


def transcribe_channels(recognizer, path):
    import soundfile as sf

    segments = []
    with sf.SoundFile(path) as audio:
        rate = audio.samplerate
        duration = audio.frames / rate
        if not duration:
            raise ValueError(f"WAV không có mẫu âm thanh: {path.name}")
        min_frames = (rate * MIN_WINDOW_MILLISECONDS + 999) // 1000
        start = 0
        for samples in audio.blocks(blocksize=WINDOW_SECONDS * rate, dtype="float32", always_2d=True):
            end = start + len(samples)
            streams = []
            for channel in range(audio.channels):
                stream = recognizer.create_stream()
                waveform = samples[:, channel].copy()
                if len(waveform) < min_frames:
                    # Zero-pad short inputs for the encoder without extending timestamps.
                    waveform.resize(min_frames)
                stream.accept_waveform(rate, waveform)
                streams.append(stream)
            try:
                recognizer.decode_streams(streams)
            except RuntimeError as error:
                raise RuntimeError(
                    f"Gipformer lỗi ở {path.name}, đoạn {start / rate:.3f}–{end / rate:.3f}s"
                ) from error
            for channel, stream in enumerate(streams, 1):
                transcript = stream.result.text.strip()
                if transcript:
                    segments.append(
                        {
                            "start": round(start / rate, 3),
                            "end": round(end / rate, 3),
                            "channel": channel,
                            "text": LONG_NUMBER.sub("[ẩn chuỗi số]", transcript),
                        }
                    )
            start = end
    return {
        "File_Name": path.name,
        "model": MODEL_ID,
        "model_revision": MODEL_REVISION,
        "duration_seconds": round(duration, 3),
        "segments": segments,
    }
