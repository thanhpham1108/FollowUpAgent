"""Synthetic concurrent downloads may overlap. The STT adapter must run serially."""

import asyncio
import threading

import pytest

from app.audio import transcription


def test_stt_serializes_calls_and_removes_only_its_downloads(tmp_path, monkeypatch):
    sentinel = tmp_path / "keep"
    sentinel.write_text("unchanged")
    entered = threading.Event()
    release = threading.Event()
    order = []

    async def download(url, task_id):
        path = tmp_path / task_id
        path.write_text(url)
        return path

    def transcribe(path):
        order.append(("start", path.name))
        if path.name == "first":
            entered.set()
            assert release.wait(timeout=5)
        result = path.read_text()
        order.append(("end", path.name))
        return result

    async def run():
        slots = asyncio.Semaphore(1)
        monkeypatch.setattr(transcription, "_stt_semaphore", slots)

        def launch(name):
            return asyncio.create_task(
                transcription.transcribe_remote_recording(
                    "fixture:" + name,
                    name,
                    download=download,
                    transcribe=transcribe,
                )
            )

        first = launch("first")
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            second = launch("second")
            await asyncio.sleep(0)
            assert slots.locked() and (tmp_path / "second").exists()
        finally:
            release.set()
        assert await asyncio.gather(first, second) == ["fixture:first", "fixture:second"]

    asyncio.run(run())
    assert order == [("start", "first"), ("end", "first"), ("start", "second"), ("end", "second")]
    assert list(tmp_path.iterdir()) == [sentinel]


def test_decoder_error_removes_the_download(tmp_path):
    path = tmp_path / "fake.wav"

    async def download(url, task_id):
        path.touch()
        return path

    def fail(_):
        raise RuntimeError("decoder error")

    with pytest.raises(RuntimeError, match="decoder error"):
        asyncio.run(
            transcription.transcribe_remote_recording("demo", "id", download=download, transcribe=fail)
        )
    assert not path.exists()
