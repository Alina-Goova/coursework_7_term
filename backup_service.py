import json
import os
import zipfile
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from audit import log_action
from models import Backup, DataObject
from scanner import compute_sha256

BACKUP_DIR = "backups_storage"
os.makedirs(BACKUP_DIR, exist_ok=True)

def create_backup(db: Session, user_id: int, backup_type: str = "full") -> Backup:
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    ts_str = now.strftime("%Y%m%d_%H%M%S")
    zip_name = f"backup_{backup_type}_{ts_str}.zip"
    zip_path = os.path.join(BACKUP_DIR, zip_name)

    query = db.query(DataObject)
    if backup_type == "incremental":
        last_backup = db.query(Backup).filter(Backup.status == "success").order_by(Backup.created_at.desc()).first()
        if last_backup:
            query = query.filter(DataObject.created_at >= last_backup.created_at)

    objects = query.all()
    snapshot = [
        {
            "id": o.id,
            "name": o.name,
            "file_path": o.file_path,
            "type": o.type,
            "size_bytes": o.size_bytes,
            "owner_id": o.owner_id,
            "created_at": o.created_at.isoformat(),
            "checksum": o.checksum,
            "category": o.category,
            "retention_until": o.retention_until.isoformat() if o.retention_until else None,
            "status": o.status
        }
        for o in objects
    ]

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("metadata_snapshot.json", json.dumps(snapshot, ensure_ascii=False, indent=2))

    checksum = compute_sha256(zip_path)
    backup = Backup(
        type=backup_type,
        file_path=zip_path,
        created_at=now,
        checksum=checksum,
        status="success",
        created_by=user_id
    )
    db.add(backup)
    db.commit()
    db.refresh(backup)
    log_action(db, user_id, "backup_create", details=f"Создана {backup_type} резервная копия {zip_name}")
    return backup

def restore_backup(db: Session, backup_id: int, user_id: int) -> int:
    backup = db.query(Backup).filter(Backup.id == backup_id).first()
    if not backup or not os.path.exists(backup.file_path):
        raise ValueError("Файл резервной копии не найден")

    current_hash = compute_sha256(backup.file_path)
    if current_hash != backup.checksum:
        raise ValueError("Нарушена целостность резервной копии: несовпадение SHA-256")

    with zipfile.ZipFile(backup.file_path, "r") as zf:
        data = json.loads(zf.read("metadata_snapshot.json").decode("utf-8"))

    restored = 0
    for item in data:
        existing = db.query(DataObject).filter(DataObject.id == item["id"]).first()
        if existing:
            existing.status = item["status"]
            existing.category = item["category"]
            existing.name = item["name"]
        else:
            db.add(DataObject(
                id=item["id"],
                name=item["name"],
                file_path=item["file_path"],
                type=item["type"],
                size_bytes=item["size_bytes"],
                owner_id=item["owner_id"],
                created_at=datetime.fromisoformat(item["created_at"]),
                checksum=item["checksum"],
                category=item["category"],
                status=item["status"]
            ))
        restored += 1

    db.commit()
    log_action(db, user_id, "backup_restore", details=f"Восстановлено {restored} записей из копии ID={backup.id}")
    return restored
