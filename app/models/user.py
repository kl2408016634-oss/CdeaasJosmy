"""
User Model

Security Design Notes:
- firebase_uid links to Firebase Authentication (source of truth for identity)
- Role field controls access: 'user' or 'admin'
- Admins can view audit logs and metrics but CANNOT decrypt files
- password_hash stores bcrypt-hashed passwords for real authentication
"""

from sqlalchemy import Column, String, DateTime, Boolean
from sqlalchemy.sql import func
from app.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True)  # UUID
    firebase_uid = Column(String(128), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False)
    display_name = Column(String(255), nullable=True)
    password_hash = Column(String(255), nullable=True)  # bcrypt hash for real auth
    role = Column(String(10), default="user", nullable=False)  # 'user' or 'admin'
    is_suspended = Column(Boolean, default=False, nullable=False)  # Admin can suspend; suspended users cannot login
    deleted_at = Column(DateTime, nullable=True)  # Soft delete: when set, user cannot login and is hidden from default list
    created_at = Column(DateTime, server_default=func.now())
    last_login = Column(DateTime, nullable=True)
