import argparse
import hashlib
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from audit import log_action
from auth import hash_password
from classifier import run_classification
from backup_service import BACKUP_DIR
from database import Base, SessionLocal, engine
from models import AuditLog, Backup, Classification, DataObject, RetentionRule, Role, User


def ensure_base_schema_and_users(db):
    Base.metadata.create_all(bind=engine)

    if db.query(Role).count() == 0:
        roles = {
            name: Role(name=name)
            for name in ["owner", "steward", "admin", "auditor"]
        }
        db.add_all(roles.values())
        db.commit()
    else:
        roles = {r.name: r for r in db.query(Role).all()}

    users_spec = [
        ("admin@fa.ru", "admin123", "admin", "Администратор Хранилища"),
        ("steward@fa.ru", "steward123", "steward", "Дата-Стюард Кафедры ИТ"),
        ("owner@fa.ru", "owner123", "owner", "Иванов П.С. (Преподаватель)"),
        ("auditor@fa.ru", "auditor123", "auditor", "Смирнова Е.В. (Аудитор ИБ)"),
    ]
    existing_emails = {u.email for u in db.query(User).all()}
    for email, pwd, rname, fname in users_spec:
        if email not in existing_emails:
            db.add(User(
                email=email,
                password_hash=hash_password(pwd),
                role_id=roles[rname].id,
                full_name=fname,
            ))
    db.commit()

    if db.query(RetentionRule).count() == 0:
        rules = [
            RetentionRule(category="ВКР", retention_period_days=1825, action="archive"),
            RetentionRule(category="РПД", retention_period_days=1460, action="archive"),
            RetentionRule(category="Приказы", retention_period_days=3650, action="archive"),
            RetentionRule(category="Отчёты НИР", retention_period_days=1825, action="archive"),
            RetentionRule(category="Логи и временные", retention_period_days=90, action="delete"),
            RetentionRule(category="Общие документы", retention_period_days=1095, action="archive"),
        ]
        db.add_all(rules)
        db.commit()

    return {u.email: u for u in db.query(User).all()}


def seed_realistic_archive(reset: bool = False):
    db = SessionLocal()
    try:
        users = ensure_base_schema_and_users(db)
        owner = users["owner@fa.ru"]
        steward = users["steward@fa.ru"]
        admin = users["admin@fa.ru"]

        removed_backups = 0
        if reset:
            # Резервные копии: удаляем и записи, и сами архивы из каталога хранения
            backups = db.query(Backup).all()
            for backup in backups:
                if backup.file_path.startswith(f"{BACKUP_DIR}{os.sep}") and os.path.exists(backup.file_path):
                    os.remove(backup.file_path)
            removed_backups = len(backups)
            db.query(Backup).delete()
            db.query(Classification).delete()
            db.query(AuditLog).delete()
            db.query(DataObject).delete()
            db.commit()

        now = datetime.now(ZoneInfo("Europe/Moscow"))

        # Единые хеши для демонстрации полных дубликатов (Redundant)
        rpd_hash = hashlib.sha256(b"rpd_data_ecology_2025_2026_v1").hexdigest()
        lecture_hash = hashlib.sha256(b"lecture_video_streaming_kafka_2025").hexdigest()
        order_hash = hashlib.sha256(b"order_dean_schedule_2026").hexdigest()

        sample_objects = [
            # Актуальные и уникальные документы архива вуза
            DataObject(
                name="РПД_Экология_данных_2025_2026.pdf",
                file_path="/archive/rpd/2025/РПД_Экология_данных_2025_2026.pdf",
                type="document",
                size_bytes=14_850_000,
                owner_id=owner.id,
                created_at=now - timedelta(days=75),
                modified_at=now - timedelta(days=20),
                last_accessed_at=now - timedelta(days=2),
                checksum=rpd_hash,
                category="РПД",
                retention_until=(now + timedelta(days=1380)).date(),
                status="active",
            ),
            DataObject(
                name="Лекция_04_Распределенные_хранилища.mp4",
                file_path="/archive/media/2025/Лекция_04_Распределенные_хранилища.mp4",
                type="media",
                size_bytes=680_000_000,
                owner_id=owner.id,
                created_at=now - timedelta(days=60),
                modified_at=now - timedelta(days=60),
                last_accessed_at=now - timedelta(days=4),
                checksum=lecture_hash,
                category="Отчёты НИР",
                retention_until=(now + timedelta(days=1750)).date(),
                status="active",
            ),
            DataObject(
                name="Приказ_об_утверждении_тем_ВКР_ИД23.pdf",
                file_path="/archive/orders/2026/Приказ_об_утверждении_тем_ВКР_ИД23.pdf",
                type="document",
                size_bytes=3_420_000,
                owner_id=steward.id,
                created_at=now - timedelta(days=30),
                modified_at=now - timedelta(days=30),
                last_accessed_at=now - timedelta(days=1),
                checksum=order_hash,
                category="Приказы",
                retention_until=(now + timedelta(days=3600)).date(),
                status="active",
            ),
            DataObject(
                name="Отчет_НИР_Анализ_качества_данных_2025.docx",
                file_path="/archive/nir/2025/Отчет_НИР_Анализ_качества_данных_2025.docx",
                type="document",
                size_bytes=28_900_000,
                owner_id=owner.id,
                created_at=now - timedelta(days=110),
                modified_at=now - timedelta(days=15),
                last_accessed_at=now - timedelta(days=7),
                checksum=hashlib.sha256(b"nir_data_quality_2025").hexdigest(),
                category="Отчёты НИР",
                retention_until=(now + timedelta(days=1700)).date(),
                status="active",
            ),

            # Избыточные данные (Redundant): полные дубликаты и промежуточные версии
            DataObject(
                name="РПД_Экология_данных_2025_2026_копия.pdf",
                file_path="/archive/departments/it/РПД_Экология_данных_2025_2026_копия.pdf",
                type="document",
                size_bytes=14_850_000,
                owner_id=owner.id,
                created_at=now - timedelta(days=50),
                modified_at=now - timedelta(days=50),
                last_accessed_at=now - timedelta(days=45),
                checksum=rpd_hash,
                category="РПД",
                retention_until=(now + timedelta(days=1380)).date(),
                status="active",
            ),
            DataObject(
                name="Лекция_04_Распределенные_хранилища_дубль.mp4",
                file_path="/archive/backup_local/Лекция_04_Распределенные_хранилища_дубль.mp4",
                type="media",
                size_bytes=680_000_000,
                owner_id=owner.id,
                created_at=now - timedelta(days=40),
                modified_at=now - timedelta(days=40),
                last_accessed_at=now - timedelta(days=39),
                checksum=lecture_hash,
                category="Отчёты НИР",
                retention_until=(now + timedelta(days=1750)).date(),
                status="active",
            ),
            DataObject(
                name="Отчет_НИР_Анализ_качества_данных_2025_v2_old.docx",
                file_path="/archive/nir/2025/Отчет_НИР_Анализ_качества_данных_2025_v2_old.docx",
                type="document",
                size_bytes=27_400_000,
                owner_id=owner.id,
                created_at=now - timedelta(days=140),
                modified_at=now - timedelta(days=120),
                last_accessed_at=now - timedelta(days=115),
                checksum=hashlib.sha256(b"nir_data_quality_2025_v2_old").hexdigest(),
                category="Отчёты НИР",
                retention_until=(now + timedelta(days=1680)).date(),
                status="active",
            ),

            # Устаревшие данные (Obsolete): истёкший срок хранения и Dark Data (>730 дней)
            DataObject(
                name="ВКР_Архив_выпускников_2019.zip",
                file_path="/archive/vkr/2019/ВКР_Архив_выпускников_2019.zip",
                type="archive",
                size_bytes=540_000_000,
                owner_id=steward.id,
                created_at=now - timedelta(days=2400),
                modified_at=now - timedelta(days=2400),
                last_accessed_at=now - timedelta(days=1600),
                checksum=hashlib.sha256(b"vkr_archive_2019").hexdigest(),
                category="ВКР",
                retention_until=(now - timedelta(days=575)).date(),
                status="active",
            ),
            DataObject(
                name="Учебный_план_бакалавриат_2020_архив.xlsx",
                file_path="/archive/rpd/2020/Учебный_план_бакалавриат_2020_архив.xlsx",
                type="table",
                size_bytes=19_200_000,
                owner_id=steward.id,
                created_at=now - timedelta(days=2000),
                modified_at=now - timedelta(days=1900),
                last_accessed_at=now - timedelta(days=920),
                checksum=hashlib.sha256(b"curriculum_2020").hexdigest(),
                category="РПД",
                retention_until=(now + timedelta(days=200)).date(),
                status="active",
            ),

            # Тривиальные данные (Trivial): пустые, временные и старые логи
            DataObject(
                name="~$Сводка_по_кафедре_черновик.docx",
                file_path="/archive/temp/~$Сводка_по_кафедре_черновик.docx",
                type="system",
                size_bytes=0,
                owner_id=owner.id,
                created_at=now - timedelta(days=25),
                modified_at=now - timedelta(days=25),
                last_accessed_at=now - timedelta(days=25),
                checksum=hashlib.sha256(b"").hexdigest(),
                category="Логи и временные",
                retention_until=(now + timedelta(days=65)).date(),
                status="active",
            ),
            DataObject(
                name="portal_access_2025_06.log",
                file_path="/archive/logs/portal_access_2025_06.log",
                type="system",
                size_bytes=95_000_000,
                owner_id=admin.id,
                created_at=now - timedelta(days=180),
                modified_at=now - timedelta(days=180),
                last_accessed_at=now - timedelta(days=180),
                checksum=hashlib.sha256(b"access_log_2025_06").hexdigest(),
                category="Логи и временные",
                retention_until=(now - timedelta(days=90)).date(),
                status="active",
            ),
            DataObject(
                name="cache_thumbnails.db",
                file_path="/archive/media/cache_thumbnails.db",
                type="system",
                size_bytes=42_500_000,
                owner_id=admin.id,
                created_at=now - timedelta(days=120),
                modified_at=now - timedelta(days=95),
                last_accessed_at=now - timedelta(days=95),
                checksum=hashlib.sha256(b"cache_thumbs_db").hexdigest(),
                category="Логи и временные",
                retention_until=(now - timedelta(days=30)).date(),
                status="active",
            ),
        ]

        db.add_all(sample_objects)
        db.commit()

        stats = run_classification(db)
        log_action(
            db,
            admin.id,
            "seed_test_data",
            details=f"Загружен тестовый набор ({len(sample_objects)} объектов). Классифицировано: {stats}",
        )
        if removed_backups:
            print(f"Удалено резервных копий: {removed_backups}")
        print(f"Готово! Добавлено объектов: {len(sample_objects)}. Классификация ROT: {stats}")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Наполнение базы тестовыми данными архива вуза")
    parser.add_argument("--reset", action="store_true", help="Очистить текущие объекты, журналы и резервные копии перед загрузкой")
    args = parser.parse_args()
    seed_realistic_archive(reset=args.reset)
