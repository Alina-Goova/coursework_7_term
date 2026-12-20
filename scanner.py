import hashlib
import os
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from audit import log_action
from models import DataObject, RetentionRule

EXT_TYPE_MAP = {
    ".pdf": "document", ".docx": "document", ".doc": "document", ".txt": "document",
    ".xlsx": "table", ".csv": "table", ".xls": "table",
    ".zip": "archive", ".rar": "archive", ".tar": "archive", ".gz": "archive",
    ".mp4": "media", ".jpg": "media", ".png": "media",
    ".tmp": "system", ".bak": "system", ".log": "system", ".cache": "system"
}

def compute_sha256(file_path: str, chunk_size: int = 65536) -> str:
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(chunk_size):
            sha256.update(chunk)
    return sha256.hexdigest()

def infer_category(path: str) -> str:
    low = path.lower()
    if "вкр" in low or "vkr" in low or "диплом" in low:
        return "ВКР"
    if "рпд" in low or "rpd" in low or "метод" in low:
        return "РПД"
    if "приказ" in low or "протокол" in low:
        return "Приказы"
    if "отчет" in low or "нир" in low:
        return "Отчёты НИР"
    if low.endswith((".log", ".tmp", ".bak")):
        return "Логи и временные"
    return "Общие документы"

def scan_directory(db: Session, root_path: str, owner_id: int) -> int:
    if not os.path.exists(root_path) or not os.path.isdir(root_path):
        raise ValueError(f"Указанный каталог не существует или недоступен: {root_path}")

    rules = {r.category: r.retention_period_days for r in db.query(RetentionRule).all()}
    added_count = 0

    for dirpath, _, filenames in os.walk(root_path):
        for fname in filenames:
            full_path = os.path.join(dirpath, fname)
            try:
                stat = os.stat(full_path)
                checksum = compute_sha256(full_path)
                _, ext = os.path.splitext(fname.lower())
                obj_type = EXT_TYPE_MAP.get(ext, "document")
                category = infer_category(full_path)
                created_dt = datetime.fromtimestamp(stat.st_ctime)
                modified_dt = datetime.fromtimestamp(stat.st_mtime)
                accessed_dt = datetime.fromtimestamp(stat.st_atime)

                retention_days = rules.get(category, 1825)
                retention_until = (created_dt + timedelta(days=retention_days)).date()

                obj = DataObject(
                    name=fname,
                    file_path=full_path,
                    type=obj_type,
                    size_bytes=stat.st_size,
                    owner_id=owner_id,
                    created_at=created_dt,
                    modified_at=modified_dt,
                    last_accessed_at=accessed_dt,
                    checksum=checksum,
                    category=category,
                    retention_until=retention_until,
                    status="active"
                )
                db.add(obj)
                added_count += 1
            except OSError:
                continue

    db.commit()
    log_action(db, owner_id, "inventory_scan", details=f"Просканирован каталог {root_path}, добавлено объектов: {added_count}")
    return added_count
