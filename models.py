from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from database import Base


class Role(Base):
    __tablename__ = "roles"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)  # owner, steward, admin, auditor
    users = relationship("User", back_populates="role")

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    full_name = Column(String(150), nullable=False)
    registration_date = Column(DateTime, default=datetime.utcnow, nullable=False)
    role = relationship("Role", back_populates="users")

class DataObject(Base):
    __tablename__ = "data_objects"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    file_path = Column(Text, nullable=True)
    type = Column(String(50), nullable=False)  # document, table, archive, media, system
    size_bytes = Column(BigInteger, nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    last_accessed_at = Column(DateTime, nullable=True)
    checksum = Column(String(64), nullable=False, index=True)
    category = Column(String(50), nullable=True)
    retention_until = Column(Date, nullable=True)
    status = Column(String(20), default="active", nullable=False)  # active, archived, deleted

    owner = relationship("User")
    classifications = relationship("Classification", back_populates="data_object", cascade="all, delete-orphan")

class Classification(Base):
    __tablename__ = "classifications"
    id = Column(Integer, primary_key=True, index=True)
    object_id = Column(Integer, ForeignKey("data_objects.id"), nullable=False)
    class_type = Column(String(20), nullable=False)  # redundant, obsolete, trivial
    reason = Column(Text, nullable=True)
    detected_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    confirmed_by = Column(Integer, ForeignKey("users.id"), nullable=True)

    data_object = relationship("DataObject", back_populates="classifications")

class Metric(Base):
    __tablename__ = "metrics"
    id = Column(Integer, primary_key=True, index=True)
    object_id = Column(Integer, ForeignKey("data_objects.id"), nullable=True)
    metric_group = Column(String(30), nullable=False)  # volume, redundancy, actuality, quality
    metric_name = Column(String(100), nullable=False)
    value = Column(Numeric(10, 4), nullable=False)
    calculated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

class AuditLog(Base):
    __tablename__ = "audit_log"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(100), nullable=False)
    object_id = Column(Integer, ForeignKey("data_objects.id"), nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)
    details = Column(Text, nullable=True)

    user = relationship("User")

class RetentionRule(Base):
    __tablename__ = "retention_rules"
    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(50), unique=True, nullable=False)
    retention_period_days = Column(Integer, nullable=False)
    action = Column(String(20), nullable=False)  # archive, delete

class Backup(Base):
    __tablename__ = "backups"
    id = Column(Integer, primary_key=True, index=True)
    type = Column(String(20), nullable=False)  # full, incremental
    file_path = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    checksum = Column(String(64), nullable=False)
    status = Column(String(20), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
