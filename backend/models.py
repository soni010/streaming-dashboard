from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from database import Base

class UserModel(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, unique=True, index=True)
    password = Column(String)
    welcome = Column(String)
    expiry = Column(String)

class StreamModel(Base):
    __tablename__ = "streams"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String)
    status = Column(String)
    url = Column(String)
    meeting_no = Column(String)
    password = Column(String)


class DashboardAccountModel(Base):
    __tablename__ = "dashboard_accounts"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    password_plain = Column(String, nullable=True)
    role = Column(String, nullable=False, index=True)
    created_by_id = Column(Integer, ForeignKey("dashboard_accounts.id"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class CoinGrantModel(Base):
    __tablename__ = "dashboard_coin_grants"

    id = Column(Integer, primary_key=True, index=True)
    recipient_id = Column(
        Integer,
        ForeignKey("dashboard_accounts.id"),
        nullable=False,
        index=True,
    )
    issuer_id = Column(
        Integer,
        ForeignKey("dashboard_accounts.id"),
        nullable=True,
        index=True,
    )
    amount = Column(Integer, nullable=False)
    remaining = Column(Integer, nullable=False)
    issued_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
