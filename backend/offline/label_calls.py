"""Resume an HR labelling batch from saved JSONL or per-channel WAV decoding."""

import sys
from datetime import datetime
from functools import partial
from pathlib import Path

from app.analysis.errors import ClassificationNeedsReview, LLMProcessingError
from app.audio import gipformer
from app.classification.ollama import OllamaUnavailable
from offline.label_files import (
    COLUMNS,
    DecisionTrace,
    append_review_or_error,
    open_label_files,
    read_completed_filenames,
)
from offline.transcripts import format_channel_transcript, read_gipformer_transcripts

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUDIO_DIR = REPO_ROOT / "data/recordings_import/audio"
DEFAULT_OUTPUT_CSV = REPO_ROOT / "data/recordings_import/auto_labels_gipformer.csv"
DEFAULT_EXPECTED_COUNT = 713

MAX_CONSECUTIVE_ERRORS = 5


def transcribe_batch_recording(recognizer, path: Path) -> dict:
    return format_channel_transcript(gipformer.transcribe_channels(recognizer, path))


async def label_recordings(
    audio_dir: Path = DEFAULT_AUDIO_DIR,
    output_csv: Path = DEFAULT_OUTPUT_CSV,
    limit: int = 0,
    resume: bool = True,
    expected_count: int | None = None,
    transcribe_fn=None,
    analyze_fn=None,
    *,
    transcript_paths: list[Path] | None = None,
    threads: int = 4,
) -> int:
    transcripts = None
    if transcript_paths:
        try:
            transcripts = read_gipformer_transcripts(transcript_paths)
        except (OSError, ValueError) as exc:
            print(f"Không thể đọc transcript Gipformer: {exc}", file=sys.stderr)
            return 2
        names = sorted(transcripts)
        source = "JSONL Gipformer"
    else:
        names = sorted(path.name for path in audio_dir.glob("*.wav") if path.is_file())
        source = str(audio_dir)

    if not names:
        print(f"Không tìm thấy bản ghi WAV trong {source}.", file=sys.stderr)
        return 2
    if expected_count is not None and len(names) != expected_count:
        print(
            f"Số bản ghi trong {source}: thấy {len(names)}, mong đợi {expected_count}.",
            file=sys.stderr,
        )
        return 2

    available_names = set(names)
    if limit > 0:
        names = names[:limit]

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    if output_csv.exists() and not resume:
        output_csv = output_csv.with_name(
            f"{output_csv.stem}_{datetime.now():%Y%m%d_%H%M%S}{output_csv.suffix}"
        )

    try:
        completed = read_completed_filenames(output_csv) if output_csv.exists() else set()
    except (OSError, ValueError) as exc:
        print(f"Không thể tiếp tục: {exc}", file=sys.stderr)
        return 2
    unknown = completed - available_names
    if unknown:
        print(f"CSV chứa file không nằm trong {source}: {sorted(unknown)[0]}", file=sys.stderr)
        return 2

    pending = set(names) - completed
    if analyze_fn is None and pending:
        from app.classification.llm import llm_service

        try:
            await llm_service.check_model_available()
        except LLMProcessingError as exc:
            print(f"Không thể bắt đầu phân tích: {exc}", file=sys.stderr, flush=True)
            return 2
        analyze_fn = llm_service.analyze_audio

    if transcripts is None and pending and transcribe_fn is None:
        try:
            recognizer = gipformer.create_recognizer(threads)
        except ImportError as exc:
            print(f"Thiếu thư viện Gipformer: {exc}. Xem hướng dẫn cài đặt trong README.md.", file=sys.stderr)
            return 2

        transcribe_fn = partial(transcribe_batch_recording, recognizer)

    failures = 0
    review_rows = 0
    consecutive_errors = 0
    done_before = len(names) - len(pending)
    print(
        f"[*] {len(names)} bản ghi từ {source}; đã hoàn thành {done_before}; output: {output_csv}", flush=True
    )

    with open_label_files(output_csv) as files:
        for index, name in enumerate(names, 1):
            if name in completed:
                print(f"[{index}/{len(names)}] Đã có: {name}", flush=True)
                continue
            print(f"[{index}/{len(names)}] Đang phân tích: {name}", flush=True)
            trace = DecisionTrace(files.trace, name)
            trace_event = trace.append_decision_trace
            try:
                stt_result = transcripts[name] if transcripts is not None else transcribe_fn(audio_dir / name)
                transcript = stt_result["text"].strip()
                analysis = await analyze_fn(
                    transcript,
                    contact_name="Ứng viên",
                    audio_duration_seconds=stt_result.get("duration_seconds"),
                    trace_callback=trace_event,
                )
                files.write_analysis(name, transcript, analysis)
                completed.add(name)
                consecutive_errors = 0
                if review_note := trace.review_note():
                    review_rows += 1
                    append_review_or_error(
                        files.errors,
                        name,
                        ClassificationNeedsReview(f"Cần nghe lại audio: {review_note}"),
                    )
                    print(f"   -> CẦN NGHE LẠI: {name} ({review_note})", flush=True)
                print(
                    f"   -> Nhóm {analysis.status_group} ({analysis.reason_code}) | "
                    f"Quyết định: {analysis.call_decision}",
                    flush=True,
                )
                print(f"   -> Summary: {analysis.summary[:100]}...", flush=True)
            except ClassificationNeedsReview as exc:
                failures += 1
                consecutive_errors = 0
                trace_event({"event": "batch_error", "outcome": "needs_review", "error": str(exc)})
                append_review_or_error(files.errors, name, exc)
                print(f"   -> CẦN NGHE LẠI: {exc}", file=sys.stderr, flush=True)
            except Exception as exc:
                failures += 1
                consecutive_errors += 1
                trace_event({"event": "batch_error", "outcome": "error", "error": str(exc)})
                print(f"   -> LỖI: {exc}", file=sys.stderr, flush=True)
                if resume:
                    append_review_or_error(files.errors, name, exc)
                else:
                    files.write_row([name, f"Lỗi: {exc}"] + [""] * (len(COLUMNS) - 2))
                if isinstance(exc, OllamaUnavailable):
                    print(
                        "Dừng batch vì Ollama chưa sẵn sàng; chạy lại với cùng CSV sau khi khắc phục.",
                        file=sys.stderr,
                    )
                    break
                if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    print(
                        f"Dừng sau {MAX_CONSECUTIVE_ERRORS} lỗi liên tiếp; kiểm tra Ollama/STT rồi chạy lại.",
                        file=sys.stderr,
                    )
                    break

    done = sum(name in completed for name in names)
    print(
        f"[+] Hoàn thành {done}/{len(names)} bản ghi; lỗi lượt này: {failures}; "
        f"dòng cần nghe lại: {review_rows}; CSV: {output_csv}"
    )
    return 0 if done == len(names) and failures == 0 else 1
