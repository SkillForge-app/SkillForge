"""Backend retention marking job."""

import logging

from backend.app.db.session import SessionLocal
from backend.app.services.retention_lifecycle import mark_pending_deletion


logger = logging.getLogger(__name__)


def run_retention_marking() -> int:
    """Mark eligible packages without physically deleting objects."""
    with SessionLocal() as db:
        try:
            marked = mark_pending_deletion(db)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Retention marking failed")
            raise

    logger.info(
        "Retention marking completed: marked=%s",
        len(marked),
    )

    return len(marked)


if __name__ == "__main__":
    run_retention_marking()
