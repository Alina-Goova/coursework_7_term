import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from models import Classification, DataObject

TRIVIAL_EXTENSIONS = {".tmp", ".bak", ".swp", ".cache", ".ds_store", ".db"}
VERSION_PATTERN = re.compile(r"(_copy|_копия|_v\d+|_old|\(\d+\))", re.IGNORECASE)

def run_classification(db: Session, dark_days_threshold: int = 730) -> dict[str, int]:
    # Очищаем неподтверждённые старые классификации перед новым прогоном
    db.query(Classification).filter(Classification.confirmed_by.is_(None)).delete()
    db.commit()

    objects: list[DataObject] = db.query(DataObject).filter(DataObject.status == "active").all()
    now = datetime.now(ZoneInfo("Europe/Moscow")).replace(tzinfo=None)  # как и даты в БД — без часового пояса
    stats = {"redundant": 0, "obsolete": 0, "trivial": 0}
    already_classified = {c.object_id for c in db.query(Classification).all()}

    # 1. Полные дубликаты по SHA-256
    checksum_groups: dict[str, list[DataObject]] = {}
    for obj in objects:
        checksum_groups.setdefault(obj.checksum, []).append(obj)

    for group in checksum_groups.values():
        if len(group) > 1:
            group.sort(key=lambda x: x.created_at)
            original = group[0]
            for dup in group[1:]:
                if dup.id not in already_classified:
                    db.add(Classification(
                        object_id=dup.id,
                        class_type="redundant",
                        reason=f"Полный дубликат файла '{original.name}' (ID={original.id}, совпадение SHA-256)",
                        detected_at=now
                    ))
                    already_classified.add(dup.id)
                    stats["redundant"] += 1

    # 2. Тривиальные, версионные и устаревшие объекты
    for obj in objects:
        if obj.id in already_classified:
            continue
        _, ext = os.path.splitext(obj.name.lower())

        if obj.size_bytes == 0 or ext in TRIVIAL_EXTENSIONS or obj.name.startswith("~$"):
            db.add(Classification(
                object_id=obj.id,
                class_type="trivial",
                reason="Нулевой размер или служебный временный файл",
                detected_at=now
            ))
            stats["trivial"] += 1
            continue

        if ext == ".log" and obj.created_at and (now - obj.created_at).days > 90:
            db.add(Classification(
                object_id=obj.id,
                class_type="trivial",
                reason="Устаревший диагностический журнал (.log старше 90 дней)",
                detected_at=now
            ))
            stats["trivial"] += 1
            continue

        if VERSION_PATTERN.search(obj.name):
            db.add(Classification(
                object_id=obj.id,
                class_type="redundant",
                reason="Признаки промежуточной версии или резервной копии в имени файла",
                detected_at=now
            ))
            stats["redundant"] += 1
            continue

        if obj.retention_until and obj.retention_until < now.date():
            db.add(Classification(
                object_id=obj.id,
                class_type="obsolete",
                reason=f"Истёк нормативный срок хранения ({obj.retention_until})",
                detected_at=now
            ))
            stats["obsolete"] += 1
            continue

        if obj.last_accessed_at and (now - obj.last_accessed_at).days > dark_days_threshold:
            db.add(Classification(
                object_id=obj.id,
                class_type="obsolete",
                reason=f"Тёмные данные (Dark Data): нет обращений более {dark_days_threshold} дней",
                detected_at=now
            ))
            stats["obsolete"] += 1

    db.commit()
    return stats
