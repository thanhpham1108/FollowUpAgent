"""Legacy compatibility re-exports for CRM webhooks and messaging channels."""

from app.crm.webhook import (
    deliver_hr_callback,
    deliver_webhook,
    notify_crm_hr_webhook,
    notify_crm_sales_webhook,
)
from app.integrations.channels import (
    send_email,
    send_message,
    send_zalo_friend_request,
    send_zalo_message,
)

WebhookPayload = dict
SalesWebhookResult = dict
HRWebhookResult = dict

__all__ = [
    "WebhookPayload",
    "SalesWebhookResult",
    "HRWebhookResult",
    "deliver_webhook",
    "deliver_hr_callback",
    "notify_crm_sales_webhook",
    "notify_crm_hr_webhook",
    "send_zalo_message",
    "send_zalo_friend_request",
    "send_email",
    "send_message",
]
