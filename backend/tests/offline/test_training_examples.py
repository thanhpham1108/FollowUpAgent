import csv
from pathlib import Path

import pytest

from training import examples


class _FakeTokenizer:
    """Deterministic word tokenizer with a short template containing the marker."""

    def __init__(self) -> None:
        self._vocab: dict[str, int] = {}

    def apply_chat_template(
        self,
        messages: list[dict],
        tokenize: bool = False,
        add_generation_prompt: bool = True,
        enable_thinking: bool = False,
    ) -> str:
        assert "DATACORE_TRANSCRIPT_PLACEHOLDER" in messages[1]["content"]
        return "<SYS> <USR> DATACORE_TRANSCRIPT_PLACEHOLDER <END>"

    def encode(self, text: str, add_special_tokens: bool = False) -> list[int]:
        ids: list[int] = []
        for token in text.split():
            if token not in self._vocab:
                self._vocab[token] = len(self._vocab) + 1
            ids.append(self._vocab[token])
        return ids


def _write_reference_csv(path: Path, rows: list[tuple[str, str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["File_Name", "AI_Reason_Code", "Review_Status"])
        writer.writerows(rows)


def test_build_dataset_splits_is_reproducible_and_excludes_needs_review(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label_path = tmp_path / "labels.csv"
    label_rows = [(f"di_lam_{i}.wav", "DI_LAM", "LABELED") for i in range(6)] + [
        ("review_1.wav", "DI_LAM", "NEEDS_REVIEW"),
    ]
    _write_reference_csv(label_path, label_rows)

    fake_transcripts = {
        name: {"text": f"unique transcript content for {name}", "duration_seconds": 12.0}
        for name, _, _ in label_rows
    }
    monkeypatch.setattr(
        examples,
        "read_gipformer_transcripts",
        lambda _paths: fake_transcripts,
    )

    first = examples.build_dataset_splits([], label_path)
    second = examples.build_dataset_splits([], label_path)

    assert first == second
    assert [row["name"] for row in first["review"]] == ["review_1.wav"]
    for split_name in ("train", "validation", "test"):
        names = {row["name"] for row in first[split_name]}
        assert "review_1.wav" not in names
    assert len(first["train"]) == 4
    assert len(first["validation"]) == 1
    assert len(first["test"]) == 1


def test_build_dataset_splits_rejects_duplicate_transcripts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    label_path = tmp_path / "labels.csv"
    label_rows = [
        ("c1.wav", "DI_LAM", "LABELED"),
        ("c2.wav", "DI_LAM", "LABELED"),
        ("c3.wav", "DI_LAM", "LABELED"),
    ]
    _write_reference_csv(label_path, label_rows)

    fake_transcripts = {
        "c1.wav": {"text": "Xin chao ung vien", "duration_seconds": 10.0},
        "c2.wav": {"text": "  xin   CHAO ung vien  ", "duration_seconds": 11.0},
        "c3.wav": {"text": "Noi dung khac hoan toan", "duration_seconds": 9.0},
    }
    monkeypatch.setattr(
        examples,
        "read_gipformer_transcripts",
        lambda _paths: fake_transcripts,
    )

    with pytest.raises(ValueError, match="transcript trống hoặc trùng"):
        examples.build_dataset_splits([], label_path)


def test_encode_transcript_prompt_clips_long_text_with_fake_tokenizer() -> None:
    tokenizer = _FakeTokenizer()
    short_row = {"text": "alpha beta gamma", "duration_seconds": 5.0}
    long_row = {"text": " ".join(f"w{i}" for i in range(120)), "duration_seconds": 120.0}

    short_ids, short_clipped = examples.encode_transcript_prompt(tokenizer, short_row, max_length=120)
    long_ids, long_clipped = examples.encode_transcript_prompt(tokenizer, long_row, max_length=100)

    separator_ids = tokenizer.encode("\n[Đã lược phần giữa]\n", add_special_tokens=False)
    first_id = tokenizer.encode("w0", add_special_tokens=False)[0]
    middle_id = tokenizer.encode("w60", add_special_tokens=False)[0]
    last_id = tokenizer.encode("w119", add_special_tokens=False)[0]

    assert short_clipped is False
    assert len(short_ids) <= 120 - examples.ANSWER_TOKENS
    assert long_clipped is True
    assert len(long_ids) == 100 - examples.ANSWER_TOKENS
    assert first_id in long_ids
    assert last_id in long_ids
    assert middle_id not in long_ids
    assert any(
        long_ids[i : i + len(separator_ids)] == separator_ids
        for i in range(len(long_ids) - len(separator_ids) + 1)
    )


def test_build_training_examples_masks_prompt_tokens_with_minus_100() -> None:
    tokenizer = _FakeTokenizer()
    answer = examples.encode_reason_completion(tokenizer, "DI_LAM", end_token=999)
    rows = [{"name": "c1.wav", "reason": "DI_LAM"}]
    encoded = {"c1.wav": [10, 20, 30]}

    built = examples.build_training_examples(rows, encoded, {"DI_LAM": answer})

    assert built == [
        {
            "input_ids": [10, 20, 30, *answer],
            "labels": [-100, -100, -100, *answer],
        }
    ]
