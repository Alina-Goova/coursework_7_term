from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from models import AuditLog


def log_action(db: Session, user_id: int, action: str, object_id: int | None = None, details: str = ""):
    entry = AuditLog(
        user_id=user_id,
        action=action,
        object_id=object_id,
        timestamp=datetime.now(ZoneInfo("Europe/Moscow")),
        details=details
    )
    db.add(entry)
    db.commit()
