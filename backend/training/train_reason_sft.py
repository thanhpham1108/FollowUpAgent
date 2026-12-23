#!/usr/bin/env python3
"""Train and evaluate a Gemma 4 reason-code adapter on saved Gipformer transcripts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import cast

if not __package__ or __package__.startswith("backend."):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.classification.codes import GROUP_CALL_DECISION, REASON_CODE_GROUP, ReasonCode
from eval.label_io import write_csv
from training.examples import (
    ANSWER_TOKENS,
    SEED,
    build_dataset_splits,
    build_training_examples,
    encode_reason_completion,
    encode_transcript_prompt,
    resample_training_rows,
)
from training.reporting import report_predictions, save_json

MODEL = "google/gemma-4-E4B-it"
MODEL_REVISION = "4ecc2ba63bcac23ba4a767fc87025b1450f84c9c"


def train_reason_adapter(args, splits, train_rows):
    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import (
        AutoConfig,
        AutoModelForMultimodalLM,
        AutoTokenizer,
        BitsAndBytesConfig,
        Trainer,
        TrainingArguments,
        default_data_collator,
        set_seed,
    )
    from transformers.trainer_utils import sort_checkpoints

    if not torch.cuda.is_available():
        raise RuntimeError("PyTorch chưa nhận GPU CUDA. Chạy trên node có GPU.")
    if int(os.environ.get("WORLD_SIZE", "1")) != 1 or torch.cuda.device_count() != 1:
        raise ValueError("Chạy một tiến trình Python và chọn một GPU được cấp qua CUDA_VISIBLE_DEVICES.")
    checkpoint = None
    if args.resume:
        # The Trainer writes its state after saving weights, optimizer and RNG.
        for directory in reversed(sort_checkpoints(str(args.out))):
            state_path = Path(directory) / "trainer_state.json"
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                continue
            if state["global_step"] == int(Path(directory).name.removeprefix("checkpoint-")):
                checkpoint = directory
                break
        if checkpoint is None:
            raise ValueError("Không có checkpoint hoàn chỉnh để tiếp tục.")
        print(f"Resume từ {checkpoint}", flush=True)
    torch.empty(8, device="cuda:0").fill_(1).sum().item()
    capability = torch.cuda.get_device_capability(0)
    bf16 = capability[0] >= 8 and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16
    print(f"GPU {torch.cuda.get_device_name(0)} · SM {capability} · {dtype}", flush=True)

    set_seed(SEED)
    revision = MODEL_REVISION if args.model == MODEL else None
    tokenizer = AutoTokenizer.from_pretrained(args.model, revision=revision)
    config = AutoConfig.from_pretrained(args.model, revision=revision)
    if config.model_type != "gemma4":
        raise ValueError("Cần checkpoint Gemma 4 dạng Transformers.")
    end_ids = tokenizer.encode("<turn|>", add_special_tokens=False)
    if len(end_ids) != 1 or end_ids[0] not in tokenizer.all_special_ids:
        raise ValueError("Tokenizer của model thiếu token kết thúc lượt Gemma 4 <turn|>.")
    answers = {
        code.value: encode_reason_completion(tokenizer, code.value, end_ids[0]) for code in REASON_CODE_GROUP
    }

    encoded = {}
    for split in ("train", "validation", "test"):
        clipped = 0
        for row in splits[split]:
            prompt, trimmed = encode_transcript_prompt(tokenizer, row, args.max_length)
            encoded[row["name"]] = prompt
            clipped += trimmed
        print(f"{split}: {clipped}/{len(splits[split])} transcript được giữ đầu và cuối.", flush=True)

    # Only the language decoder is used by this experiment.
    config.vision_config = None
    config.audio_config = None
    config.use_cache = False
    model = AutoModelForMultimodalLM.from_pretrained(
        args.model,
        revision=revision,
        config=config,
        dtype=dtype,
        device_map={"": 0},
        attn_implementation="sdpa" if capability[0] >= 7 else "eager",
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=dtype,
        ),
    )
    model = get_peft_model(
        model,
        LoraConfig(
            r=16,
            lora_alpha=32,
            lora_dropout=0.05,
            bias="none",
            task_type="CAUSAL_LM",
            target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        ),
        revision=revision,
    )
    model.print_trainable_parameters()

    class CompletionTrainer(Trainer):
        def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
            labels = inputs.pop("labels")
            # Batch size is one. Only project positions that predict the answer into the vocabulary.
            positions = torch.where(labels[0, 1:] != -100)[0]
            outputs = model(**inputs, logits_to_keep=positions, use_cache=False)
            loss = torch.nn.functional.cross_entropy(outputs.logits[0].float(), labels[0, positions + 1])
            if not torch.isfinite(loss):
                raise RuntimeError("Loss không hữu hạn. Kiểm tra precision và kernel của GPU.")
            return (loss, outputs) if return_outputs else loss

    if args.smoke:
        shortest = min(splits["train"], key=lambda row: len(encoded[row["name"]]))
        longest = max(splits["train"], key=lambda row: len(encoded[row["name"]]))
        train_rows = [shortest, longest]
    trainer = CompletionTrainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(args.out),
            num_train_epochs=args.epochs,
            max_steps=2 if args.smoke else -1,
            per_device_train_batch_size=1,
            per_device_eval_batch_size=1,
            gradient_accumulation_steps=1 if args.smoke else 8,
            gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
            bf16=bf16,
            fp16=not bf16,
            optim="adamw_torch",
            learning_rate=1e-4,
            weight_decay=0.01,
            warmup_steps=0 if args.smoke else 0.05,
            logging_steps=1 if args.smoke else 5,
            save_strategy="no" if args.smoke else "steps",
            save_steps=20,
            save_total_limit=2,
            eval_strategy="no" if args.smoke else "epoch",
            prediction_loss_only=True,
            seed=SEED,
            data_seed=SEED,
            report_to="none",
            push_to_hub=False,
        ),
        train_dataset=build_training_examples(train_rows, encoded, answers),
        eval_dataset=build_training_examples(splits["validation"], encoded, answers),
        data_collator=default_data_collator,
        processing_class=tokenizer,
    )
    trainer.model_accepts_loss_kwargs = False
    if trainer.accelerator.scaler is not None:
        # A smaller starting scale avoids losing the first FP16 updates on older GPUs.
        trainer.accelerator.scaler = torch.amp.GradScaler("cuda", init_scale=256.0)
    if args.smoke:
        probe = next(parameter for name, parameter in model.named_parameters() if ".lora_B." in name)
        before = probe.detach().clone()
    trainer.train(resume_from_checkpoint=checkpoint)
    if args.smoke and torch.equal(before, probe.detach()):
        raise RuntimeError("Smoke test: bước tối ưu chưa cập nhật trọng số LoRA.")
    trainer.save_model(str(args.out / "adapter"))
    print(f"VRAM peak reserved {torch.cuda.max_memory_reserved() / 1024**3:.2f} GiB", flush=True)

    model.eval()

    @torch.inference_mode()
    def predict_reason_codes(label, rows):
        predictions = {}
        for i, row in enumerate(rows, 1):
            prompt = encoded[row["name"]]
            token_ids = torch.tensor([prompt], device="cuda:0")
            output = model.generate(
                input_ids=token_ids,
                attention_mask=torch.ones_like(token_ids),
                max_new_tokens=ANSWER_TOKENS,
                do_sample=False,
                eos_token_id=[end_ids[0], tokenizer.eos_token_id],
                pad_token_id=tokenizer.pad_token_id,
                use_cache=True,
            )
            text = tokenizer.decode(output[0, len(prompt) :], skip_special_tokens=True)
            try:
                decoded = json.loads(cast(str, text))
                reason = decoded["reason_code"] if isinstance(decoded, dict) else ""
            except (ValueError, KeyError):
                reason = ""
            group = REASON_CODE_GROUP.get(cast(ReasonCode, reason)) if isinstance(reason, str) else None
            predictions[row["name"]] = {
                "reason": reason if group else "",
                "action": GROUP_CALL_DECISION[group] if group else "",
            }
            if i % 10 == 0 or i == len(rows):
                print(f"{label}: {i}/{len(rows)}", flush=True)
        return predictions

    if args.smoke:
        predict_reason_codes("smoke", [max(splits["validation"], key=lambda row: len(encoded[row["name"]]))])
        print("SMOKE OK. Đã cập nhật adapter, lưu được checkpoint và chạy generate.", flush=True)
        return

    test_rows = splits["test"]
    with model.disable_adapter():
        base = report_predictions(
            args.out / "base_test.csv", test_rows, predict_reason_codes("base", test_rows)
        )
    tuned = report_predictions(args.out / "lora_test.csv", test_rows, predict_reason_codes("lora", test_rows))
    scores = {"base": base, "lora": tuned}
    save_json(
        args.out / "test_metrics.json",
        {
            "reference": "Sol 6.2 AI_Reason_Code",
            "checkpoint": args.model,
            "revision": revision,
            **scores,
            "test_count": len(test_rows),
        },
    )
    write_csv(
        args.out / "test_scores.csv",
        (
            "Model",
            "Test_Count",
            "Reason_Accuracy_Pct",
            "Status_Group_Accuracy_Pct",
            "Reason_Macro_F1",
            "Coverage_Pct",
        ),
        (
            (
                label,
                len(test_rows),
                f"{result['reason_accuracy_all'] * 100:.2f}",
                f"{result['status_group_accuracy_all'] * 100:.2f}",
                f"{result['reason_macro_f1_all']:.4f}",
                f"{result['coverage'] * 100:.2f}",
            )
            for label, result in scores.items()
        ),
    )
    for label, result in scores.items():
        print(
            f"{label}: reason accuracy toàn test {result['reason_accuracy_all']:.2%}, "
            f"group accuracy toàn test {result['status_group_accuracy_all']:.2%}, "
            f"Macro-F1 {result['reason_macro_f1_all']:.4f}, coverage {result['coverage']:.2%}",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcripts", type=Path, nargs="+", required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--max-length", type=int, default=2048)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.epochs < 1 or args.max_length < 1:
        parser.error("epochs và max-length phải là số dương.")
    if sum((args.prepare_only, args.smoke, args.resume)) > 1:
        parser.error("Chỉ dùng tối đa một trong --prepare-only, --smoke và --resume.")

    splits = build_dataset_splits(args.transcripts, args.labels)
    train_rows = resample_training_rows(splits["train"])
    summary = {
        name: dict(sorted(Counter(row["reason"] for row in rows).items())) for name, rows in splits.items()
    }
    source_hashes = []
    for path in [*args.transcripts, args.labels]:
        with path.open("rb") as handle:
            source_hashes.append(hashlib.file_digest(handle, "sha256").hexdigest())
    details = {
        "model": args.model,
        "revision": MODEL_REVISION if args.model == MODEL else None,
        "seed": SEED,
        "max_length": args.max_length,
        "epochs": args.epochs,
        "reference": "Sol 6.2 AI_Reason_Code",
        "train_rows_after_resampling": len(train_rows),
        "splits": summary,
        "source_hashes": source_hashes,
    }
    manifest = args.out / "split_manifest.json"
    if args.resume:
        if details != json.loads(manifest.read_text(encoding="utf-8")):
            raise ValueError("Resume yêu cầu cùng dữ liệu và cấu hình của lượt train ban đầu.")
    else:
        args.out.mkdir(parents=True, exist_ok=False)
        save_json(manifest, details)
        write_csv(
            args.out / "split.csv",
            ("File_Name", "AI_Reason_Code", "Split"),
            ((row["name"], row["reason"], split) for split, rows in splits.items() for row in rows),
        )
    print(json.dumps(details, ensure_ascii=False, indent=2), flush=True)
    if not args.prepare_only:
        train_reason_adapter(args, splits, train_rows)


if __name__ == "__main__":
    main()
