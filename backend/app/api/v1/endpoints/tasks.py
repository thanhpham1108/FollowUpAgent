"""Map the v1 polling projection to its public response."""

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import Services
from app.schemas.response import TaskStatusResponse

router = APIRouter()


@router.get(
    "/{task_id}",
    response_model=TaskStatusResponse,
    name="get_task_status",
    operation_id="get_task_status_api_v1_tasks__task_id__get",
    summary="Get Task Status",
)
async def get_analysis_status(task_id: str, services: Services) -> TaskStatusResponse:
    """
    Tra cứu trạng thái xử lý của một task theo task_id.
    CRM sử dụng endpoint này để kiểm tra tiến trình (Polling).

    Trả về:
    - pending: Đang chờ trong hàng đợi
    - processing: Đang xử lý (STT / LLM)
    - completed: Hoàn thành, kết quả đã gửi về CRM
    - failed: Pipeline xử lý gặp lỗi
    - webhook_failed: Phân tích xong nhưng gửi Webhook thất bại
    """
    record = await services.lookup(task_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy task với mã: {task_id}",
        )
    return TaskStatusResponse(**asdict(record))


get_task_status = get_analysis_status
