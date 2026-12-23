"""Stream CRM recordings to the v1 task directory with size and extension checks."""

import logging
from pathlib import Path

import httpx

from app.analysis.errors import AudioDownloadError, AudioValidationError
from app.core.config import settings

logger = logging.getLogger(__name__)


async def download_recording(audio_url: str, task_id: str) -> Path:
    """
    1. Kiểm tra extension từ URL.
    2. Dùng httpx.AsyncClient tải audio từ URL nội bộ CRM (Stream nhận header trước để check size).
    3. Lưu vào: AUDIO_DOWNLOAD_DIR/{task_id}_{filename}
    4. Trả về đường dẫn local tới file đã tải dạng Path object.
    """
    # Lấy extension từ URL
    url_path = Path(audio_url.split("?")[0])  # Loại bỏ query params nếu có
    extension = url_path.suffix.lower().lstrip(".")

    # 1. Kiểm tra extension hợp lệ
    if extension not in settings.allowed_extensions_list:
        raise AudioValidationError(
            f"Định dạng file .{extension} không được hỗ trợ. Chỉ chấp nhận: {settings.ALLOWED_AUDIO_EXTENSIONS}"
        )

    # Đảm bảo thư mục lưu trữ tồn tại
    download_dir = Path(settings.AUDIO_DOWNLOAD_DIR)
    download_dir.mkdir(parents=True, exist_ok=True)

    # Đặt tên file theo chuẩn: {task_id}_{filename}
    dest_file_path = download_dir / f"{task_id}_{url_path.name}"

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            async with client.stream("GET", audio_url) as response:
                if response.status_code != 200:
                    raise AudioDownloadError(
                        f"Không thể tải file, CRM phản hồi mã lỗi: {response.status_code}"
                    )

                # 2. Kiểm tra kích thước file qua Header Content-Length (nếu có)
                content_length = response.headers.get("Content-Length")
                max_bytes = settings.MAX_AUDIO_SIZE_MB * 1024 * 1024
                if content_length and int(content_length) > max_bytes:
                    raise AudioValidationError(
                        f"File vượt quá dung lượng cho phép ({settings.MAX_AUDIO_SIZE_MB}MB)"
                    )

                # Đề phòng trường hợp server không trả về Content-Length, ta cộng dồn để check dung lượng
                bytes_downloaded = 0
                with open(dest_file_path, "wb") as f:
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        bytes_downloaded += len(chunk)
                        if bytes_downloaded > max_bytes:
                            # Xóa file tạm đang ghi dở trước khi raise lỗi
                            if dest_file_path.exists():
                                dest_file_path.unlink()
                            raise AudioValidationError(
                                f"File tải về thực tế vượt quá giới hạn dung lượng ({settings.MAX_AUDIO_SIZE_MB}MB)"
                            )

                        f.write(chunk)

        logger.info("Đã tải audio cho %s", task_id)
        return dest_file_path

    except httpx.HTTPError as he:
        logger.error("Lỗi mạng khi tải audio cho %s (%s)", task_id, type(he).__name__)
        raise AudioDownloadError(f"Lỗi mạng khi tải file từ CRM: {he}")
    except Exception as e:
        if not isinstance(e, (AudioValidationError, AudioDownloadError)):
            logger.error("Lỗi khi tải audio cho %s (%s)", task_id, type(e).__name__)
            raise AudioDownloadError(f"Quá trình tải file thất bại: {e}")
        raise


# Backward-compatible import for manual download clients.
download_audio = download_recording
