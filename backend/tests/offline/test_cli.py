"""CLI regression fixtures executed from a directory without a project dotenv or real recordings."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.audio.gipformer import MODEL_ID

BACKEND = Path(__file__).resolve().parents[2]


def _run(cwd, import_root, *args):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "PYTHONPATH": str(import_root),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    return subprocess.run(
        [sys.executable, "-B", *args],
        cwd=cwd,
        check=True,
        timeout=30,
        env=env,
        capture_output=True,
    ).stdout


@pytest.mark.parametrize(
    "module",
    [
        "scripts.auto_label_ground_truth",
        "scripts.transcribe_gipformer",
        "scripts.download_recordings",
        "scripts.load_test",
        "eval.score_batch",
        "eval.train_reason_sft",
        "training.train_reason_sft",
    ],
)
def test_help_matches_direct_script_and_both_module_styles(tmp_path, module):
    script = BACKEND / (module.replace(".", "/") + ".py")

    def options(*args):
        help_text = _run(tmp_path, *args)
        usage, _, details = help_text.partition(b"\n\n")
        assert usage.startswith(b"usage:")
        # argparse displays the actual invoked program and wraps the usage accordingly.
        return re.findall(rb"--[a-z-]+", usage), details

    direct = options(tmp_path, script, "--help")
    assert options(BACKEND, "-m", module, "--help") == direct
    assert options(BACKEND.parent, "-m", "backend." + module, "--help") == direct


@pytest.mark.skipif(sys.version_info < (3, 11), reason="SFT uses hashlib.file_digest")
def test_sft_prepare_only_creates_the_same_manifest_through_the_legacy_entry(tmp_path):
    labels = tmp_path / "labels.csv"
    records = tmp_path / "batch.jsonl"
    labels.write_text(
        "File_Name,AI_Reason_Code,Review_Status\n"
        + "".join(f"{i}.wav,KHACH_BAN,LABELED\n" for i in range(5)),
        encoding="utf-8",
    )
    with records.open("w", encoding="utf-8") as f:
        for i in range(5):
            line = {
                "File_Name": f"{i}.wav",
                "duration_seconds": 10,
                "segments": [{"start": 0, "end": 10, "channel": 1, "text": f"synthetic {i}"}],
                "model": MODEL_ID,
            }
            f.write(json.dumps(line) + "\n")
    reports = []
    for package in ("training", "eval"):
        output = tmp_path / package
        _run(
            tmp_path,
            tmp_path,
            BACKEND / package / "train_reason_sft.py",
            "--labels",
            labels,
            "--transcripts",
            records,
            "--out",
            output,
            "--prepare-only",
        )
        reports.append({p.name: p.read_bytes() for p in output.iterdir()})
    assert set(reports[0]) == {"split.csv", "split_manifest.json"}
    assert reports[0] == reports[1]
    assert json.loads(reports[0]["split_manifest.json"])["seed"] == 42
