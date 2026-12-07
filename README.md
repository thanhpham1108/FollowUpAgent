# FollowUpAgent

FastAPI nhận cuộc gọi tuyển dụng từ CRM, tải audio, chuyển lời nói thành transcript, phân loại bằng Ollama, tạo lịch follow-up và gửi kết quả về webhook. Code chạy trong `backend/`; dữ liệu và tài liệu nằm riêng.

## Cấu trúc repo

```text
backend/
  app/
    api/              FastAPI endpoints
    audio/            tải audio, STT, chuẩn hóa transcript
    classification/   reason code, prompt, Ollama
    followup/         lịch chăm sóc
    integrations/     webhook CRM
    core/             cấu hình, database, models
    schemas/          request/response
  scripts/            tải recording, gán nhãn, load test
  tests/             kiểm tra hành vi hiện hành
  eval/              bộ đánh giá LLM và dữ liệu mẫu
  perf/              Locust
  deploy/            systemd
Reports/                 báo cáo, slide và tài liệu lịch sử (có trong Git)
thanh-workspace/         hướng dẫn đang dùng, ghi chú và API contract (có trong Git)
data/                   audio và CSV chạy thực tế (không đưa vào Git)
.env.example            mẫu cấu hình; `.env` thật ở repo root
```

## Chạy trên server

Các lệnh dưới đây chạy từ **repo root** (`~/datacore/FollowUpAgent`); `.env` và `data/` vẫn ở root. Cần Python 3.10+, PostgreSQL và Ollama đang chạy. Cài dependency theo môi trường CUDA của server rồi cài `backend/requirements.txt`.

```bash
python -m pip install -r backend/requirements.txt
python -m uvicorn --app-dir backend app.main:app --host 0.0.0.0 --port 18000
```

Nếu dùng systemd, file unit ở `backend/deploy/followup-agent.service`; cài lại unit sau khi chuyển cấu trúc:

```bash
bash backend/deploy/setup_service.sh
```

## Script và tài liệu

```bash
python backend/scripts/download_recordings.py --out-dir data/recordings_import --select all --download
PYTHONPATH=backend python -m eval.run_eval
```

Xem [hướng dẫn tải audio](thanh-workspace/guides/audio-from-crm-api.md), [quy tắc gán nhãn hiện tại](thanh-workspace/guides/labeling-guideline.md), [ghi chú workspace](thanh-workspace/README.md) và [mục lục báo cáo](Reports/README.md).

### Gán nhãn AI bằng Gipformer và Gemma trên server

Chạy từ repo root trong Conda env `datacore`. Đặt hai dòng sau trong `.env` ở repo root:

```dotenv
OLLAMA_API_BASE_URL=http://localhost:11434/v1
OLLAMA_MODEL_NAME=gemma4:e4b
```

Với đầu vào WAV, cài thêm thư viện Gipformer vào env đang dùng (Python 3.10–3.13).

```bash
conda activate datacore
python -m pip install 'sherpa-onnx>=1.13,<2' 'sherpa-onnx-core>=1.13,<2' 'huggingface-hub>=0.20' 'soundfile>=0.12,<1'
python -u backend/scripts/auto_label_ground_truth.py --limit 10
```

Script mặc định chép WAV bằng Gipformer từ `data/recordings_import/audio/`, sau đó gửi transcript sang Ollama với endpoint và model trong cấu hình. Kết quả ghi vào `data/recordings_import/auto_labels_gipformer.csv` cùng trace và error log. Bỏ `--limit 10` để chạy hết 713 file. Lần chạy tiếp theo bỏ qua các dòng đã có nhãn trong cùng CSV.

Nếu đã có hai file JSONL Gipformer trên server, dùng `--transcripts` để chạy ngay bước phân loại. Chế độ này chỉ cần thư viện cho bước Ollama. Xem [hướng dẫn chạy 713 recording](thanh-workspace/guides/relabel-713.md) để lấy lệnh đầy đủ và cách chạy trong tmux.

### Chép WAV bằng Gipformer

Đặt WAV trong `data/recordings_import/audio/` và chạy từ thư mục gốc với [uv](https://docs.astral.sh/uv/getting-started/installation/):

```bash
uv run backend/scripts/transcribe_gipformer.py
```

Script chọn WAV có tên đứng sau `22052024.wav` (361 file còn lại trong bộ 713 file). Gipformer chạy trên CPU và chép riêng từng kênh theo khoảng 20 giây. Dùng `--audio-dir` nếu WAV nằm ở thư mục khác và `--limit 3` nếu muốn chép thử ba file đầu của lô này.

Đầu ra là `data/recordings_import/gipformer_remaining.jsonl`, một dòng cho mỗi WAV. Chạy lại với cùng thư mục audio và cùng file đầu ra để tiếp tục từ dòng đã lưu cuối cùng. Nếu đã chạy thử với `--limit`, bỏ cờ đó để chạy hết lô. Bản transcript của 352 file đầu nằm trong `gipformer_18483292_22052024.jsonl`. `PHOWHISPER_MODEL` là cấu hình của dịch vụ FastAPI. Kiểm tra thông tin cá nhân trong transcript trước khi chia sẻ.

Không đưa `.env`, audio, CSV nhãn hoặc model weights vào Git.
