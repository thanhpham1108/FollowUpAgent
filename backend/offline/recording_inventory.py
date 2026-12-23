"""Read a consistent recordings inventory and download WAVs with bounded retries."""

import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+\Z")


class RecordingError(Exception):
    """An API response or download cannot be used safely."""


def fetch_json(url: str, timeout: int, *, opener=urlopen) -> object:
    request = Request(url, headers={"Accept": "application/json"})
    with opener(request, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "").lower()
        if "json" not in content_type:
            raise RecordingError(f"Expected JSON at {url}; got {content_type or 'unknown type'}")
        return json.load(response)


def fetch_inventory(server: str, page_size: int, timeout: int, *, fetch=fetch_json) -> list[str]:
    """Fetch all pages and reject inconsistent or incomplete pagination."""
    offset = 0
    expected_count: int | None = None
    ids: list[str] = []

    while expected_count is None or offset < expected_count:
        url = f"{server}/recordings?{urlencode({'limit': page_size, 'offset': offset})}"
        page = fetch(url, timeout)
        if not isinstance(page, dict):
            raise RecordingError(f"Expected an object at offset {offset}")

        count = page.get("count")
        actual_offset = page.get("offset")
        actual_limit = page.get("limit")
        recordings = page.get("recordings")
        if (
            type(count) is not int
            or count < 0
            or type(actual_offset) is not int
            or actual_offset != offset
            or type(actual_limit) is not int
            or actual_limit <= 0
            or not isinstance(recordings, list)
        ):
            raise RecordingError(f"Invalid pagination response at offset {offset}: {page!r}")
        if expected_count is None:
            expected_count = count
        elif count != expected_count:
            raise RecordingError(f"Count changed while paging: {expected_count} -> {count}")
        if len(recordings) > actual_limit or offset + len(recordings) > count:
            raise RecordingError(f"Invalid page size at offset {offset}")
        if count > offset and not recordings:
            raise RecordingError(f"Empty page before count={count} at offset {offset}")
        for call_id in recordings:
            if not isinstance(call_id, str) or not ID_PATTERN.fullmatch(call_id):
                raise RecordingError(f"Invalid recording ID at offset {offset}: {call_id!r}")

        ids.extend(recordings)
        print(f"List: {len(ids)}/{count} IDs (offset {offset})", flush=True)
        offset += len(recordings)

    if len(ids) != len(set(ids)):
        raise RecordingError("The API returned duplicate IDs across pages; list may have changed")
    return ids


def has_wav_header(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < 44:
        return False
    with path.open("rb") as handle:
        header = handle.read(12)
    return header[:4] in (b"RIFF", b"RIFX", b"RF64") and header[8:12] == b"WAVE"


def download_recording_with_retry(
    server: str,
    call_id: str,
    audio_dir: Path,
    timeout: int,
    *,
    opener=urlopen,
    sleep=time.sleep,
) -> str:
    target = audio_dir / f"{call_id}.wav"
    if has_wav_header(target):
        return "existing"

    partial = audio_dir / f"{call_id}.wav.part"
    url = f"{server}/media/play/{call_id}.wav"
    for attempt in range(1, 4):
        try:
            request = Request(url, headers={"Accept": "audio/wav, application/octet-stream"})
            with opener(request, timeout=timeout) as response, partial.open("wb") as output:
                content_type = response.headers.get("Content-Type", "").lower()
                if "html" in content_type or "json" in content_type:
                    raise RecordingError(f"Audio endpoint returned {content_type} for {call_id}")
                content_length = response.headers.get("Content-Length")
                received = 0
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
                    received += len(chunk)
                if content_length is not None and received != int(content_length):
                    raise RecordingError(f"Incomplete WAV for {call_id}: {received}/{content_length} bytes")
            if not has_wav_header(partial):
                raise RecordingError(f"Downloaded data is not WAV for {call_id}")
            partial.replace(target)
            return "downloaded"
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, RecordingError) as exc:
            partial.unlink(missing_ok=True)
            if attempt == 3:
                raise RecordingError(f"{call_id}: {exc}") from exc
            sleep(attempt)
    raise AssertionError("Unreachable")
