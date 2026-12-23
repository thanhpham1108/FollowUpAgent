#!/usr/bin/env python3
"""Inventory and download recordings from the recordings API, not /deals.

Examples:
  python backend/scripts/download_recordings.py --out-dir data/recordings_import
  python backend/scripts/download_recordings.py --out-dir data/recordings_import \
      --ids-file data/new_recording_ids.txt --download
  python backend/scripts/download_recordings.py --out-dir data/recordings_import \
      --select highest-id --count 100 --download

The highest numeric IDs are not necessarily the newest recordings. Use that
selection only if the API owner confirms how IDs are assigned.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from offline import recording_inventory as inventory_api
from offline.recording_inventory import ID_PATTERN as ID_PATTERN
from offline.recording_inventory import RecordingError
from offline.recording_inventory import has_wav_header as valid_wav

__all__ = [
    "RecordingError",
    "ID_PATTERN",
    "DEFAULT_SERVER",
    "main",
    "fetch_inventory",
    "get_json",
    "select_ids",
    "valid_wav",
    "download_one",
    "write_lines",
]


DEFAULT_SERVER = "http://192.168.25.175:8000"


def get_json(url: str, timeout: int) -> object:
    return inventory_api.fetch_json(url, timeout, opener=urlopen)


def fetch_inventory(server: str, page_size: int, timeout: int) -> list[str]:
    return inventory_api.fetch_inventory(server, page_size, timeout, fetch=get_json)


def download_one(server: str, call_id: str, audio_dir: Path, timeout: int) -> str:
    return inventory_api.download_recording_with_retry(
        server,
        call_id,
        audio_dir,
        timeout,
        opener=urlopen,
        sleep=time.sleep,
    )


def select_ids(
    inventory: list[str], selection: str | None, count: int | None, ids_file: Path | None
) -> list[str]:
    if ids_file is not None:
        requested = [line.strip() for line in ids_file.read_text(encoding="utf-8").splitlines()]
        requested = list(dict.fromkeys(call_id for call_id in requested if call_id))
        if not requested:
            raise RecordingError(f"No IDs in {ids_file}")
        available = set(inventory)
        missing = [call_id for call_id in requested if call_id not in available]
        if missing:
            raise RecordingError(f"{len(missing)} selected IDs absent from API; first: {missing[0]}")
        return requested

    if selection is None:
        return []
    if selection == "all":
        return inventory.copy()
    if count is None or count <= 0:
        raise RecordingError("--count must be positive for first, last or highest-id")
    if count > len(inventory):
        raise RecordingError(f"Requested {count} IDs, but API has {len(inventory)}")
    if selection == "first":
        return inventory[:count]
    if selection == "last":
        return inventory[-count:]
    if selection == "highest-id":
        if any(not call_id.isascii() or not call_id.isdecimal() for call_id in inventory):
            raise RecordingError("highest-id requires numeric ASCII IDs")
        return sorted(inventory, key=lambda call_id: (int(call_id), call_id), reverse=True)[:count]
    raise RecordingError(f"Unknown selection: {selection}")


def write_lines(path: Path, values: list[str]) -> None:
    path.write_text("".join(f"{value}\n" for value in values), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inventory and download the recordings API (not /deals).",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--server", default=DEFAULT_SERVER, help="Base URL without /docs")
    parser.add_argument("--out-dir", type=Path, default=Path("data/recordings_import"))
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--timeout", type=int, default=60)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--ids-file", type=Path, help="File with exact call IDs to download")
    choice.add_argument("--select", choices=["first", "last", "highest-id", "all"])
    parser.add_argument("--count", type=int, help="Number of IDs for first, last or highest-id")
    parser.add_argument("--download", action="store_true", help="Download selected IDs")
    args = parser.parse_args(argv)

    if args.page_size <= 0 or args.timeout <= 0:
        parser.error("--page-size and --timeout must be positive")
    if args.server.rstrip("/").endswith("/docs"):
        parser.error("--server must be the base URL, without /docs")
    if args.download and not (args.select or args.ids_file):
        parser.error("Choose --select or --ids-file before --download")
    if args.count is not None and args.select not in ("first", "last", "highest-id"):
        parser.error("--count only applies to first, last or highest-id")

    server = args.server.rstrip("/")
    try:
        inventory = fetch_inventory(server, args.page_size, args.timeout)
        selected = select_ids(inventory, args.select, args.count, args.ids_file)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        write_lines(args.out_dir / "all_call_ids.txt", inventory)
        manifest = {
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "server": server,
            "total": len(inventory),
            "selection": "ids-file" if args.ids_file else args.select,
            "selected_count": len(selected),
            "note": "ID or API list order does not establish recording date",
        }
        (args.out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if selected:
            write_lines(args.out_dir / "selected_call_ids.txt", selected)
        print(f"Inventory: {len(inventory)} IDs -> {args.out_dir / 'all_call_ids.txt'}")
        if not selected:
            print("Inventory only. Select exact IDs or a confirmed ordering before download.")
            return 0
        print(f"Selected: {len(selected)} IDs -> {args.out_dir / 'selected_call_ids.txt'}")
        if not args.download:
            return 0

        audio_dir = args.out_dir / "audio"
        audio_dir.mkdir(exist_ok=True)
        failed: list[str] = []
        for index, call_id in enumerate(selected, 1):
            try:
                result = download_one(server, call_id, audio_dir, args.timeout)
                print(f"[{index}/{len(selected)}] {result}: {call_id}", flush=True)
            except RecordingError as exc:
                failed.append(call_id)
                print(f"[{index}/{len(selected)}] ERROR: {exc}", file=sys.stderr, flush=True)
        write_lines(args.out_dir / "failed_call_ids.txt", failed)
        print(f"Done: {len(selected) - len(failed)}/{len(selected)} WAV files available")
        return 1 if failed else 0
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, RecordingError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
