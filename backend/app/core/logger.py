"""Compatibility helper for callers of the original logger module."""

import logging

from app.core.config import settings
from app.core.telemetry import configure_application_logging


def get_logger(name: str) -> logging.Logger:
    configure_application_logging(settings.LOG_LEVEL)
    return logging.getLogger(name)
