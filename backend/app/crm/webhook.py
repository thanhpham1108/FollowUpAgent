import asyncio
import logging

import httpx
from pydantic import BaseModel

from app.core.config import settings

logger = logging.getLogger(__name__)


async def deliver_webhook(
    payload: BaseModel | dict,
    target_url: str | None = None,
) -> bool:
    """
    1. POST WebhookPayload as JSON to target_url (defaults to settings.WEBHOOK_URL).
    2. Retry with exponential backoff (base * 2**(attempt - 1)).
    3. Log success/failure details.
    4. Return True on success, False after retries are exhausted. Never raises.
    """
    url = target_url or settings.WEBHOOK_URL
    if not url:
        logger.error("Không thể gửi Webhook: WEBHOOK_URL chưa được cấu hình trong hệ thống.")
        return False

    json_data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload

    max_retries = settings.WEBHOOK_MAX_RETRIES
    base_backoff = settings.WEBHOOK_RETRY_BACKOFF

    async with httpx.AsyncClient(timeout=15) as client:
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"Đang gửi Webhook tới {url} (Lần thử {attempt}/{max_retries})...")
                response = await client.post(url, json=json_data)
                response.raise_for_status()

                logger.info(f"Gửi Webhook thành công! CRM phản hồi mã trạng thái: {response.status_code}")
                return True

            except Exception as e:
                logger.warning(f"Lần thử thứ {attempt} thất bại do lỗi: {e}")

                if attempt < max_retries:
                    sleep_time = base_backoff * (2 ** (attempt - 1))
                    logger.info(f"Sẽ thử lại sau {sleep_time} giây...")
                    await asyncio.sleep(sleep_time)
                else:
                    logger.error(f"Gửi Webhook thất bại hoàn toàn sau {max_retries} lần thử liên tiếp.")

    return False


async def deliver_hr_callback(payload: BaseModel | dict) -> bool:
    """Deliver HR analysis callback to CRM using CRM_WEBHOOK_URL or WEBHOOK_URL fallback."""
    url = settings.CRM_WEBHOOK_URL or settings.WEBHOOK_URL
    if not settings.CRM_WEBHOOK_URL:
        logger.warning("CRM_WEBHOOK_URL chưa được cấu hình, sử dụng WEBHOOK_URL mặc định.")

    return await deliver_webhook(payload=payload, target_url=url)


async def notify_crm_sales_webhook(payload: dict) -> bool:
    """Deliver Sales analysis callback to CRM using CRM_SALES_WEBHOOK_URL or WEBHOOK_URL fallback."""
    url = settings.CRM_SALES_WEBHOOK_URL or settings.WEBHOOK_URL
    if not settings.CRM_SALES_WEBHOOK_URL:
        logger.warning("CRM_SALES_WEBHOOK_URL chưa được cấu hình, sử dụng WEBHOOK_URL mặc định.")

    return await deliver_webhook(payload=payload, target_url=url)


async def notify_crm_hr_webhook(payload: dict) -> bool:
    """Legacy wrapper delegating HR webhook delivery to deliver_hr_callback."""
    return await deliver_hr_callback(payload=payload)
