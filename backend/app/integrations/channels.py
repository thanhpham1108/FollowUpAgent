import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


async def send_zalo_message(zalo_user_id: str, message: str) -> dict:
    """Gửi tin nhắn phản hồi CSKH qua Zalo OA API."""
    url = "https://openapi.zalo.me/v3.0/oa/message/cs"
    headers = {
        "access_token": settings.ZALO_OA_ACCESS_TOKEN,
        "Content-Type": "application/json",
    }
    payload = {
        "recipient": {"user_id": zalo_user_id},
        "message": {"text": message},
    }

    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            logger.info(f"Zalo đã gửi tới khách hàng {zalo_user_id}: {data}")
            return {"success": True, "response": data}
        except httpx.HTTPError as e:
            logger.error(f"Gửi Zalo thất bại: {e}")
            return {"success": False, "error": str(e)}


async def send_zalo_friend_request(phone: str) -> dict:
    """Gửi lời mời kết bạn Zalo qua số điện thoại nếu chưa có zalo_id."""
    url = "https://openapi.zalo.me/v2.0/oa/message"
    headers = {"access_token": settings.ZALO_OA_ACCESS_TOKEN}
    payload = {
        "phone": phone,
        "template_id": "friend_request",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        try:
            resp = await client.post(url, headers=headers, json=payload)
            data = resp.json()
            return {"success": True, "response": data}
        except Exception as e:
            logger.error(f"Gửi lời mời kết bạn Zalo qua SĐT thất bại: {e}")
            return {"success": False, "error": str(e)}


async def send_email(to_email: str, subject: str, body: str) -> dict:
    """Placeholder: Gửi email qua SMTP hoặc dịch vụ mail nội bộ của công ty."""
    logger.info(f"[EMAIL MOCKUP] To: {to_email} | Subject: {subject}")
    # TODO: Cấu hình với thư viện smtplib khi kết nối máy chủ Mail thực tế
    return {"success": True, "channel": "email", "note": "placeholder"}


async def send_message(channel: str, contact_info: dict, message: str) -> dict:
    """Hàm trung chuyển (Router) lựa chọn kênh liên lạc phù hợp dựa trên thông tin sẵn có."""
    if channel == "zalo" and contact_info.get("zalo_id"):
        return await send_zalo_message(contact_info["zalo_id"], message)

    elif channel == "zalo" and contact_info.get("phone"):
        # Chiến lược dự phòng: dùng SĐT gửi tin (Zalo OA CS yêu cầu user liên hệ trước hoặc dùng SĐT)
        return await send_zalo_message(contact_info["phone"], message)

    elif channel == "email" and contact_info.get("email"):
        return await send_email(
            contact_info["email"],
            subject="Thông tin liên hệ tự động hệ thống",
            body=message,
        )
    else:
        logger.warning(f"Không tìm thấy thông tin liên lạc hợp lệ cho kênh={channel}: {contact_info}")
        return {"success": False, "error": "No valid contact info"}
