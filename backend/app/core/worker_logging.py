"""Worker startup logging integration."""

import logging
import sys

from backend.app.pipeline.core_adapter import (
    PipelineUnavailable,
    import_ai_module,
)

logger = logging.getLogger("skillforge.worker_logging")

_ai_handler: logging.Handler | None = None


def configure_worker_logging() -> bool:
    """Install optional AI JSON logging once per process."""
    global _ai_handler

    if _ai_handler is not None:
        return True

    try:
        module = import_ai_module("core.ops.logs")
    except PipelineUnavailable:
        logger.warning("AI JSON logging is unavailable")
        return False

    handler = module.install_json_logs(sys.stdout)

    for name in module.LOGGERS:
        logging.getLogger(name).propagate = False

    _ai_handler = handler
    return True
