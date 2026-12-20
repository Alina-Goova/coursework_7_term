import hashlib
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from audit import log_action
from auth import get_current_user, hash_password, require_roles, verify_password
from backup_service import create_backup, restore_backup
from classifier import run_classification
from database import Base, SessionLocal, engine, get_db
from metrics_engine import calculate_ecology_report
from models import (
    AuditLog,
    Backup,
    Classification,
    DataObject,
    RetentionRule,
    Role,
    User,
)
from scanner import scan_directory

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Система классификации ROT-данных в архиве вуза")
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SECRET_KEY", "finuniv-data-ecology-2026-secret"))
templates = Jinja2Templates(directory="templates")

def seed_initial_data():
    db = SessionLocal()
    try:
        if db.query(Role).count() == 0:
            roles = {
                name: Role(name=name)
                for name in ["owner", "steward", "admin", "auditor"]
            }
            db.add_all(roles.values())
            db.commit()

            users = [
                User(email="admin@fa.ru", password_hash=hash_password("admin123"), role_id=roles["admin"].id, full_name="Администратор Хранилища"),
                User(email="steward@fa.ru", password_hash=hash_password("steward123"), role_id=roles["steward"].id, full_name="Дата-Стюард Кафедры"),
                User(email="owner@fa.ru", password_hash=hash_password("owner123"), role_id=roles["owner"].id, full_name="Преподаватель (Владелец)"),
                User(email="auditor@fa.ru", password_hash=hash_password("auditor123"), role_id=roles["auditor"].id, full_name="Аудитор ИБ")
            ]
            db.add_all(users)
            db.commit()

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

            # Демонстрационный набор объектов архива вуза
            now = datetime.now(ZoneInfo("Europe/Moscow"))
            dup_hash = hashlib.sha256(b"rpd_data_ecology_2024_content").hexdigest()
            demo_objects = [
                DataObject(name="РПД_Экология_данных_2025.pdf", type="document", size_bytes=15_400_000, owner_id=users[2].id, created_at=now - timedelta(days=120), last_accessed_at=now - timedelta(days=5), checksum=dup_hash, category="РПД", retention_until=(now + timedelta(days=1300)).date()),
                DataObject(name="РПД_Экология_данных_2025_копия.pdf", type="document", size_bytes=15_400_000, owner_id=users[2].id, created_at=now - timedelta(days=90), last_accessed_at=now - timedelta(days=80), checksum=dup_hash, category="РПД", retention_until=(now + timedelta(days=1300)).date()),
                DataObject(name="ВКР_ИД19-1_Сборник_2020.zip", type="archive", size_bytes=420_000_000, owner_id=users[2].id, created_at=now - timedelta(days=2100), last_accessed_at=now - timedelta(days=1500), checksum=hashlib.sha256(b"vkr_2020").hexdigest(), category="ВКР", retention_until=(now - timedelta(days=200)).date()),
                DataObject(name="~$Отчет_кафедры_черновик.tmp", type="system", size_bytes=0, owner_id=users[2].id, created_at=now - timedelta(days=40), last_accessed_at=now - timedelta(days=40), checksum=hashlib.sha256(b"").hexdigest(), category="Логи и временные", retention_until=(now - timedelta(days=10)).date()),
                DataObject(name="Отчет_НИР_2022_v2_old.docx", type="document", size_bytes=38_500_000, owner_id=users[2].id, created_at=now - timedelta(days=900), last_accessed_at=now - timedelta(days=800), checksum=hashlib.sha256(b"nir_old").hexdigest(), category="Отчёты НИР", retention_until=(now + timedelta(days=900)).date()),
            ]
            db.add_all(demo_objects)
            db.commit()
            run_classification(db)
    finally:
        db.close()

seed_initial_data()

@app.exception_handler(HTTPException)
async def custom_http_exception_handler(request: Request, exc: HTTPException):
    if exc.status_code == 401:
        return RedirectResponse(url="/login", status_code=303)
    return templates.TemplateResponse(
        "error.html",
        {"request": request, "status_code": exc.status_code, "detail": exc.detail},
        status_code=exc.status_code
    )

@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return templates.TemplateResponse(
        "error.html",
        {"request": request, "status_code": 404, "detail": "Запрашиваемая страница не найдена."},
        status_code=404
    )

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request, "error": None})

@app.post("/login")
def login_action(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse("login.html", {"request": request, "error": "Неверный логин или пароль"}, status_code=400)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)

@app.get("/logout")
def logout_action(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)

@app.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    cost_per_gb: float = 4.5,
    kwh_per_gb: float = 0.18,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    report = calculate_ecology_report(db, cost_per_gb_rub=cost_per_gb, kwh_per_gb_month=kwh_per_gb)
    users_count = db.query(User).count()
    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "user": user,
        "report": report,
        "users_count": users_count,
        "cost_per_gb": cost_per_gb,
        "kwh_per_gb": kwh_per_gb
    })

@app.get("/objects", response_class=HTMLResponse)
def objects_list(
    request: Request,
    q: str | None = "",
    category: str | None = "",
    sort_by: str | None = "id",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    query = db.query(DataObject).filter(DataObject.status != "deleted")
    if q:
        query = query.filter(DataObject.name.ilike(f"%{q}%"))
    if category:
        query = query.filter(DataObject.category == category)

    if sort_by == "size":
        query = query.order_by(DataObject.size_bytes.desc())
    elif sort_by == "name":
        query = query.order_by(DataObject.name.asc())
    elif sort_by == "accessed":
        query = query.order_by(DataObject.last_accessed_at.asc())
    else:
        query = query.order_by(DataObject.id.desc())

    objects = query.all()
    classifications = {c.object_id: c for c in db.query(Classification).all()}
    return templates.TemplateResponse("objects.html", {
        "request": request,
        "user": user,
        "objects": objects,
        "classifications": classifications,
        "q": q,
        "category": category,
        "sort_by": sort_by
    })

@app.post("/objects/create")
def create_object(
    name: str = Form(...),
    type: str = Form(...),
    size_bytes: int = Form(...),
    category: str = Form(...),
    user: User = Depends(require_roles(["owner", "steward", "admin"])),
    db: Session = Depends(get_db)
):
    if size_bytes < 0:
        raise HTTPException(status_code=400, detail="Размер объекта не может быть отрицательным")
    now = datetime.now(ZoneInfo("Europe/Moscow"))
    checksum = hashlib.sha256(f"{name}_{size_bytes}_{now.timestamp()}".encode()).hexdigest()
    obj = DataObject(
        name=name,
        type=type,
        size_bytes=size_bytes,
        owner_id=user.id,
        created_at=now,
        last_accessed_at=now,
        checksum=checksum,
        category=category,
        retention_until=(now + timedelta(days=1095)).date(),
        status="active"
    )
    db.add(obj)
    db.commit()
    db.refresh(obj)
    log_action(db, user.id, "create", obj.id, f"Добавлен объект '{name}'")
    run_classification(db)
    return RedirectResponse(url="/objects", status_code=303)

@app.post("/objects/{obj_id}/action")
def object_lifecycle_action(
    obj_id: int,
    action: str = Form(...),  # confirm, archive, delete
    user: User = Depends(require_roles(["steward", "admin"])),
    db: Session = Depends(get_db)
):
    obj = db.query(DataObject).filter(DataObject.id == obj_id).first()
    if not obj:
        raise HTTPException(status_code=404, detail="Объект данных не найден")

    if action == "confirm" and user.role.name in ["steward", "admin"]:
        cls = db.query(Classification).filter(Classification.object_id == obj_id).first()
        if cls:
            cls.confirmed_by = user.id
            log_action(db, user.id, "confirm_classification", obj.id, f"Подтверждён класс {cls.class_type}")
    elif action == "archive" and user.role.name == "admin":
        obj.status = "archived"
        log_action(db, user.id, "archive", obj.id, f"Объект '{obj.name}' переведён в холодный архив")
    elif action == "delete" and user.role.name == "admin":
        obj.status = "deleted"
        log_action(db, user.id, "delete", obj.id, f"Безопасное удаление объекта '{obj.name}'")
    else:
        raise HTTPException(status_code=403, detail="Недопустимое действие для вашей роли")

    db.commit()
    return RedirectResponse(url="/objects", status_code=303)

@app.post("/scan")
def run_scan_endpoint(
    folder_path: str = Form(...),
    user: User = Depends(require_roles(["steward", "admin"])),
    db: Session = Depends(get_db)
):
    try:
        scan_directory(db, folder_path, user.id)
        run_classification(db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return RedirectResponse(url="/objects", status_code=303)

@app.get("/admin", response_class=HTMLResponse)
def admin_panel(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    users = db.query(User).all()
    roles = db.query(Role).all()
    backups = db.query(Backup).order_by(Backup.created_at.desc()).all()
    logs = db.query(AuditLog).order_by(AuditLog.timestamp.desc()).limit(50).all()
    rules = db.query(RetentionRule).all()
    return templates.TemplateResponse("admin.html", {
        "request": request,
        "user": user,
        "users": users,
        "roles": roles,
        "backups": backups,
        "logs": logs,
        "rules": rules
    })

@app.post("/admin/users/{target_user_id}/role")
def change_user_role(
    target_user_id: int,
    role_id: int = Form(...),
    user: User = Depends(require_roles(["admin"])),
    db: Session = Depends(get_db)
):
    target = db.query(User).filter(User.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    target.role_id = role_id
    db.commit()
    log_action(db, user.id, "role_change", details=f"Изменена роль пользователя {target.email} на role_id={role_id}")
    return RedirectResponse(url="/admin", status_code=303)

@app.post("/admin/backups/create")
def backup_create_endpoint(
    backup_type: str = Form("full"),
    user: User = Depends(require_roles(["admin"])),
    db: Session = Depends(get_db)
):
    create_backup(db, user.id, backup_type)
    return RedirectResponse(url="/admin", status_code=303)

@app.post("/admin/backups/{backup_id}/restore")
def backup_restore_endpoint(
    backup_id: int,
    user: User = Depends(require_roles(["admin"])),
    db: Session = Depends(get_db)
):
    try:
        restore_backup(db, backup_id, user.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return RedirectResponse(url="/admin", status_code=303)

@app.get("/about", response_class=HTMLResponse)
def about_page(request: Request, user: User = Depends(get_current_user)):
    return templates.TemplateResponse("about.html", {"request": request, "user": user})
