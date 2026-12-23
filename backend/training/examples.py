"""Deterministic label splits and tokenization. No training framework needed on import."""

import hashlib
import json
import math
import random
from collections import Counter, defaultdict

from app.classification.analysis_prompt import REASON_GUIDE
from app.classification.codes import REASON_CODE_GROUP
from eval.label_io import REFERENCE_COLUMNS, read_labels
from offline.transcripts import read_gipformer_transcripts

SEED = 42
ANSWER_TOKENS = 32
SYSTEM = (
    "Phân loại cuộc gọi tuyển dụng theo quy tắc dưới đây. Xác định vai dựa vào mạch "
    "hỏi đáp và ưu tiên quyết định cuối của ứng viên. Số kênh là kênh WAV, không "
    "cố định vai HR hay ứng viên. Hai kênh cùng mốc thuộc cùng một đoạn. "
    "Lời HR đề xuất hoặc tiếng vâng xã giao chưa đủ để xác nhận ứng viên đi làm. "
    "Chỉ trả một object JSON có khóa reason_code.\n" + REASON_GUIDE
)


def build_dataset_splits(transcript_paths, label_path):
    transcripts = read_gipformer_transcripts(transcript_paths)
    labels = read_labels(label_path, REFERENCE_COLUMNS)
    if transcripts.keys() != labels.keys():
        raise ValueError(
            f"File_Name không khớp: {len(labels.keys() - transcripts.keys())} thiếu transcript, "
            f"{len(transcripts.keys() - labels.keys())} thiếu nhãn Sol."
        )
    by_code = defaultdict(list)
    review = []
    fingerprints = set()
    for name in sorted(labels):
        reason = labels[name]["reason"]
        status = labels[name].get("review")
        if reason not in REASON_CODE_GROUP or status not in {"LABELED", "NEEDS_REVIEW"}:
            raise ValueError(f"{name}: kiểm tra lại AI_Reason_Code và Review_Status.")
        row = {"name": name, "reason": reason, **transcripts[name]}
        if status == "NEEDS_REVIEW":
            review.append(row)
            continue
        fingerprint = hashlib.sha256(" ".join(row["text"].split()).casefold().encode()).digest()
        if fingerprint in fingerprints or not row["text"].strip():
            raise ValueError(f"{name}: transcript trống hoặc trùng trong tập chia.")
        fingerprints.add(fingerprint)
        by_code[reason].append(row)

    rng = random.Random(SEED)
    splits = {"train": [], "validation": [], "test": [], "review": review}
    for reason in sorted(by_code):
        rows = by_code[reason]
        rng.shuffle(rows)
        # With one or two calls, keep the class in training and report its test support.
        heldout = max(1, round(len(rows) / 10)) if len(rows) >= 3 else 0
        splits["test"].extend(rows[:heldout])
        splits["validation"].extend(rows[heldout : 2 * heldout])
        splits["train"].extend(rows[2 * heldout :])
    for rows in splits.values():
        rows.sort(key=lambda row: row["name"])
    if not all(splits[name] for name in ("train", "validation", "test")):
        raise ValueError("Cần có dữ liệu train, validation và test.")
    return splits


def resample_training_rows(rows):
    counts = Counter(row["reason"] for row in rows)
    majority = max(counts.values())
    balanced = []
    for row in rows:
        count = counts[row["reason"]]
        copies = min(4, round(math.sqrt(majority / count))) if count >= 5 else 1
        balanced.extend([row] * copies)
    return balanced


def encode_transcript_prompt(tokenizer, row, max_length):
    marker = "DATACORE_TRANSCRIPT_PLACEHOLDER"
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Thời lượng {row['duration_seconds']:g} giây.\nTranscript:\n{marker}"},
    ]
    prefix, suffix = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    ).split(marker)
    head = tokenizer.encode(prefix, add_special_tokens=False)
    tail = tokenizer.encode(suffix, add_special_tokens=False)
    body = tokenizer.encode(row["text"].strip(), add_special_tokens=False)
    separator = tokenizer.encode("\n[Đã lược phần giữa]\n", add_special_tokens=False)
    budget = max_length - len(head) - len(tail) - ANSWER_TOKENS
    if budget <= len(separator) + 32:
        raise ValueError("max-length quá thấp cho prompt và câu trả lời.")
    clipped = len(body) > budget
    if clipped:
        start = (budget - len(separator)) // 4
        end = budget - len(separator) - start
        body = body[:start] + separator + body[-end:]
    return head + body + tail, clipped


def encode_reason_completion(tokenizer, reason, end_token):
    answer = tokenizer.encode(json.dumps({"reason_code": reason}), add_special_tokens=False)
    result = answer + [end_token]
    if len(result) > ANSWER_TOKENS:
        raise ValueError(f"reason_code dài quá giới hạn: {reason}")
    return result


def build_training_examples(rows, encoded, answers):
    result = []
    for row in rows:
        prompt = encoded[row["name"]]
        answer = answers[row["reason"]]
        result.append({"input_ids": prompt + answer, "labels": [-100] * len(prompt) + answer})
    return result
