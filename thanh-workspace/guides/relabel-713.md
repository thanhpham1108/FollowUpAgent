# Chạy lại nhãn AI cho 713 recording trên server

Thực hiện từ `~/datacore/FollowUpAgent` trên `ood-master`, trong Conda env `datacore`. Batch dùng Gipformer để chép audio và Gemma trên Ollama để dự đoán nhãn. Hai cột Human dành cho người duyệt.

## 1. Lấy phiên bản logic mới

Nếu server chưa có nhánh `refactor/repo-layout`:

```bash
cd ~/datacore/FollowUpAgent
git status --short
git fetch origin refactor/repo-layout
git switch --track origin/refactor/repo-layout
```

Nếu đã có nhánh này trên server, dùng `git switch refactor/repo-layout` và `git pull --ff-only`. Nếu `git switch` báo file local cản trở, dừng và xem `git status`; không dùng `reset --hard` hoặc xóa CSV/audio để ép chuyển nhánh.

## 2. Kiểm tra audio và Ollama

```bash
conda activate datacore
find data/recordings_import/audio -maxdepth 1 -type f -name '*.wav' | wc -l
curl -fsS http://localhost:11434/v1/models
```

Số WAV phải là **713** nếu chạy từ audio. Cập nhật hai dòng sau trong `.env` ở repo root trên server:

```dotenv
OLLAMA_API_BASE_URL=http://localhost:11434/v1
OLLAMA_MODEL_NAME=gemma4:e4b
```

Nếu đã từng `export OLLAMA_MODEL_NAME` hoặc `OLLAMA_API_BASE_URL` trong shell, dùng `unset OLLAMA_MODEL_NAME OLLAMA_API_BASE_URL` để script lấy hai giá trị từ `.env`.

Nếu bạn tự chạy `ollama serve`, giữ nó trong một session tmux riêng để đóng tab SSH mà dịch vụ vẫn chạy. Khi đã có tiến trình phục vụ endpoint, dùng tiến trình đó.

```bash
tmux new -s ollama
ollama serve
```

Nhấn `Ctrl-b` rồi `d` ở session Ollama trước khi vào session gán nhãn. Kiểm tra `ollama ps` sau khi model đã tải nếu transcript dài hoặc hay timeout. Cột `CONTEXT` cho biết context đang cấp, còn `PROCESSOR` cho biết model chạy trên CPU hay GPU. Nếu log Ollama báo cắt prompt, tăng `OLLAMA_CONTEXT_LENGTH` khi khởi động dịch vụ theo bộ nhớ server.

Nếu chạy từ WAV, cài thư viện Gipformer trong env `datacore` (Python 3.10–3.13).

```bash
python -m pip install 'sherpa-onnx>=1.13,<2' 'sherpa-onnx-core>=1.13,<2' 'huggingface-hub>=0.20' 'soundfile>=0.12,<1'
```

## 3. Chạy 10 file đầu

Với WAV, script kiểm tra đủ 713 file trước khi xử lý 10 file đầu.

```bash
python -u backend/scripts/auto_label_ground_truth.py --limit 10
```

Trong bộ ID đã gửi, `18522754.wav` và `18571597.wav` nằm trong 10 tên đầu khi sắp xếp. Kiểm tra hai dòng này, nghe audio và đọc summary; kết quả mong đợi lần lượt là `DI_LAM` và `HEN_PHONG_VAN` với ngày hẹn phỏng vấn trống. Đây là mốc so sánh, không đảm bảo model sẽ tự ra đúng; nếu lệch, xem trace trước khi chạy tiếp.

Đọc nhanh các cột quan trọng mà không phải mở toàn bộ transcript dài:

```bash
python - <<'PY'
import csv
from pathlib import Path

path = Path('data/recordings_import/auto_labels_gipformer.csv')
with path.open(encoding='utf-8-sig', newline='') as handle:
    rows = list(csv.DictReader(handle))
print('Số dòng thành công:', len(rows))
for row in rows:
    if row['File_Name'] in {'18522754.wav', '18571597.wav'}:
        print('\n', row['File_Name'], row['AI_Reason_Code'], row['AI_Status_Group'])
        print('Ngày phỏng vấn:', row['AI_Appointment_Date'] or 'null')
        print('Summary:', row['AI_Summary'])
PY
```

## 4. Chạy toàn bộ và tiếp tục khi bị ngắt

Sau khi kiểm tra mẫu, mở tmux và chạy toàn bộ. Output của tiến trình vào file log.

```bash
tmux new -s gipformer-label
```

Trong tmux, chạy từ repo root với env `datacore` đã kích hoạt.

```bash
mkdir -p data/recordings_import
python -u backend/scripts/auto_label_ground_truth.py \
  >> data/recordings_import/auto_labels_gipformer.log 2>&1
```

Nếu đã có hai file transcript Gipformer, đặt chúng trong `data/recordings_import/` và dùng lệnh sau để đánh giá Gemma trên cùng transcript với bộ nhãn tham chiếu. Batch giữ câu chữ và thứ tự các đoạn trong JSONL, thêm mốc giờ và số kênh khi ghép prompt, rồi chạy prompt và các kiểm tra nhãn HR hiện hành. Dùng CSV riêng cho lượt đánh giá này để các dòng đã lưu từ lượt trước không bị bỏ qua. Chỉ chạy một tiến trình cho mỗi CSV.

```bash
python -u backend/scripts/auto_label_ground_truth.py \
  --transcripts data/recordings_import/gipformer_18483292_22052024.jsonl \
                data/recordings_import/gipformer_remaining.jsonl \
  --expected-count 713 \
  --output data/recordings_import/auto_labels_gipformer_jsonl.csv \
  >> data/recordings_import/auto_labels_gipformer_jsonl.log 2>&1
```

Nhấn `Ctrl-b` rồi `d` để rời tmux. Đọc tiến độ trong file log đã chọn ở lệnh chạy. Nếu Ollama hoặc STT ngắt, chạy lại cùng lệnh và cùng output sau khi xử lý lỗi. Script bỏ qua các dòng đã có kết quả và thử lại các file chưa có nhãn.

Ba file kết quả dùng cùng tên gốc. Ví dụ dưới đây là tên mặc định khi chưa đặt `--output`:

- `auto_labels_gipformer.csv` lưu nhãn AI và các cột dành cho người duyệt.
- `auto_labels_gipformer_decision_trace.jsonl` lưu output LLM từng lượt, câu bằng chứng, kết quả kiểm tra và quyết định cuối.
- `auto_labels_gipformer_error_log.csv` lưu lỗi hoặc ca cần nghe lại. File xuất hiện khi có lỗi hoặc ca cần duyệt.

Error log là lịch sử các lần lỗi; một file đã lỗi có thể thành công ở lần resume sau. Đếm dòng thành công trong CSV thay vì `wc -l`, vì transcript có thể chứa xuống dòng. Chỉ khi nghe audio và điền cột Human thì CSV mới trở thành ground truth để đánh giá model.

Batch kiểm tra endpoint và model trước khi chép WAV. `ConnectError` / `ConnectTimeout` khiến batch dừng để tiếp tục sau. `ReadTimeout` cho biết request đã gửi nhưng chưa nhận được dữ liệu trong thời gian chờ. Với phản hồi rỗng hoặc JSON không hợp lệ, xem `finish_reason`, `has_reasoning` và số token trong trace. Batch thử lại một lần trước khi ghi lỗi cho file đó.

Chạy thử với `--output data/recordings_import/auto_labels_gipformer_recheck.csv` nếu muốn đánh giá lại các dòng cũ đã được chấp nhận. Chạy tiếp với cùng CSV cũ sẽ giữ các dòng đó.

**Lưu ý ngày:** Prompt lấy ngày hiện tại trên server. Với recording được ghi vào ngày khác, “mai”, “thứ Hai tới”, “ngày 13/14” cần được người nghe đối chiếu lại với thời điểm cuộc gọi trước khi điền Human appointment date.
