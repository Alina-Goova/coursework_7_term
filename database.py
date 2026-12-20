import os

from pymongo import MongoClient
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# По умолчанию для локального запуска без доп. настройки использую SQLite
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./university_archive.db")
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017/")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_mongo_collection():
    try:
        client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=1500)
        client.admin.command("ping")
        db = client["data_ecology_db"]
        return db["analysis_results"]
    except Exception:
        return None
