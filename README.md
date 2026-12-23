# FollowUpAgent

FastAPI nhận cuộc gọi tuyển dụng từ CRM, tải audio, chuyển lời nói thành transcript, phân loại bằng Ollama, tạo lịch follow-up và gửi kết quả về webhook. Code chạy trong `backend/`. Dữ liệu và tài liệu nằm riêng.

## Cấu trúc repo

[Hướng dẫn theo module và luồng v1](thanh-workspace/guides/refactoring/12-implementation.md) · [System Design và lộ trình](thanh-workspace/guides/refactoring/README.md) · [Tra cứu tên cũ và vị trí mới](thanh-workspace/guides/refactoring/10-symbols.md)

```text
backend/
  app/
    main.py           ASGI entry point
    bootstrap.py      khởi tạo ứng dụng và kết nối các adapter
    api/              HTTP v1, validation, mapping lỗi
    analysis/         điều phối một recording, contract và interface
    audio/            tải file, PhoWhisper, Gipformer, chuẩn hóa
    classification/   taxonomy, prompt, Ollama, bằng chứng, quyết định
    followup/         tính lịch theo quy tắc
    crm/              payload và HTTP callback
    persistence/      SQLAlchemy, session, ghi và đọc kết quả
    core/             cấu hình, đồng hồ UTC, logging
    schemas/          request và response v1
    integrations/     Zalo, email và đường import tương thích
  offline/            inventory, JSONL, checkpoint và gán nhãn CSV
  eval/               scoring và LLM judge
  training/           tạo mẫu, fine-tuning và báo cáo SFT
  scripts/            CLI tương thích
  tests/              unit, contract, offline, integration, regression
  perf/               Locust và gửi request theo lô
  deploy/             unit systemd tham khảo
  requirements/       dependency theo tác vụ
Reports/              báo cáo, slide và tài liệu lịch sử
thanh-workspace/      hướng dẫn, ghi chú, System Design và API contract
data/                 audio và CSV cục bộ, không đưa vào Git
.env.example          mẫu cấu hình
```

## Phát triển local

Từ repo root và trong môi trường Python riêng, có thể chạy test bằng dữ liệu giả mà không cần GPU, CRM hay Ollama. Profile test có SQLite tạm. Cài thêm `backend/requirements/evaluation.txt` nếu cần đọc Excel.

```bash
python -m pip install -r backend/requirements/test.txt
python -m pytest -q
```

## Chạy trên server

Các lệnh dưới đây chạy từ **repo root**. Giữ `.env` và `data/` ở root. Cần Python 3.10+, PostgreSQL và Ollama đang chạy. Cài dependency theo môi trường CUDA của server rồi cài `backend/requirements.txt`.

```bash
python -m pip install -r backend/requirements.txt
python -m uvicorn --app-dir backend app.main:app --host 0.0.0.0 --port 18000
```

V1 dùng `BackgroundTasks` trong tiến trình. HTTP 202 chưa bảo đảm công việc sống qua restart. Khi chạy server, startup vẫn gọi `create_all` trên DB cấu hình. Chỉ sử dụng môi trường và DB được cấp cho tác vụ này.

File unit `backend/deploy/followup-agent.service` chứa user và đường dẫn của máy cũ. Nếu dùng systemd, đối chiếu các giá trị này với máy đích trước khi chạy script cài đặt.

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
python -m pip install -r backend/requirements/evaluation.txt -r backend/requirements/gipformer.txt
python -u backend/scripts/auto_label_ground_truth.py --limit 10
```

Script mặc định chép WAV bằng Gipformer từ `data/recordings_import/audio/`, sau đó gửi transcript sang Ollama với endpoint và model trong cấu hình. Kết quả ghi vào `data/recordings_import/auto_labels_gipformer.csv` cùng trace và error log. Bỏ `--limit 10` để chạy hết 713 file. Lần chạy tiếp theo bỏ qua các dòng đã có nhãn trong cùng CSV.

Nếu đã có hai file JSONL Gipformer trên server, dùng `--transcripts` để chạy ngay bước phân loại. Chế độ này chỉ cần thư viện cho bước Ollama. Xem [hướng dẫn chạy 713 recording](thanh-workspace/guides/relabel-713.md) để lấy lệnh đầy đủ và cách chạy trong tmux.

### Chép WAV bằng Gipformer

Đặt WAV trong `data/recordings_import/audio/`. Chạy từ repo root trên Unix với Python 3.10–3.13. Launcher dùng `fcntl` để tránh hai tiến trình cùng ghi một checkpoint.

```bash
python -m pip install -r backend/requirements/gipformer.txt
python backend/scripts/transcribe_gipformer.py
```

Script chọn WAV có tên đứng sau `22052024.wav` (361 file còn lại trong bộ 713 file). Gipformer chạy trên CPU và chép riêng từng kênh theo khoảng 20 giây. Dùng `--audio-dir` nếu WAV nằm ở thư mục khác và `--limit 3` nếu muốn chép thử ba file đầu của lô này.

Đầu ra là `data/recordings_import/gipformer_remaining.jsonl`, một dòng cho mỗi WAV. Chạy lại với cùng thư mục audio và cùng file đầu ra để tiếp tục từ dòng đã lưu cuối cùng. Nếu đã chạy thử với `--limit`, bỏ cờ đó để chạy hết lô. Bản transcript của 352 file đầu nằm trong `gipformer_18483292_22052024.jsonl`. `PHOWHISPER_MODEL` là cấu hình của dịch vụ FastAPI. Kiểm tra thông tin cá nhân trong transcript trước khi chia sẻ.

Không đưa `.env`, audio, CSV nhãn hoặc model weights vào Git.
