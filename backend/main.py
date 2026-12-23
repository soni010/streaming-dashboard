import os
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import jwt
import requests
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy import or_
from sqlalchemy.orm import Session

load_dotenv(Path(__file__).with_name(".env"), override=False)

from database import engine, Base, get_db
from models import (
    CoinGrantModel,
    DashboardAccountModel,
    StreamModel,
    UserModel,
)
from passlib.context import CryptContext

# Create database tables
Base.metadata.create_all(bind=engine)


def ensure_dashboard_password_column() -> None:
    columns = {
        column["name"]
        for column in inspect(engine).get_columns("dashboard_accounts")
    }
    if "password_plain" not in columns:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE dashboard_accounts "
                    "ADD COLUMN password_plain VARCHAR"
                )
            )


ensure_dashboard_password_column()

app = FastAPI(title="Streaming App API with PostgreSQL, Bcrypt & Zoom SDK Endpoints", version="1.0")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
dashboard_bearer = HTTPBearer(auto_error=False)

dashboard_allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "DASHBOARD_ALLOWED_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=dashboard_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

dashboard_jwt_secret = os.getenv(
    "DASHBOARD_JWT_SECRET",
    secrets.token_urlsafe(32),
)
dashboard_token_minutes = int(
    os.getenv("DASHBOARD_ACCESS_TOKEN_EXPIRE_MINUTES", "720")
)

# Zoom API & SDK Credentials (can be overridden with environment variables)
ZOOM_SDK_KEY = os.getenv("ZOOM_SDK_KEY", "YOUR_SDK_KEY")
ZOOM_SDK_SECRET = os.getenv("ZOOM_SDK_SECRET", "YOUR_SDK_SECRET")
ZOOM_SERVER_ACCOUNT_ID = os.getenv("ZOOM_SERVER_ACCOUNT_ID", "YOUR_SERVER_ACCOUNT_ID")
ZOOM_CLIENT_ID = os.getenv("ZOOM_CLIENT_ID", "YOUR_CLIENT_ID")
ZOOM_CLIENT_SECRET = os.getenv("ZOOM_CLIENT_SECRET", "YOUR_CLIENT_SECRET")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)

def generate_sdk_jwt(meeting_number: str, role: int) -> str:
    if ZOOM_SDK_KEY.startswith("YOUR_") or ZOOM_SDK_SECRET.startswith("YOUR_"):
        raise HTTPException(status_code=503, detail="Zoom SDK credentials are not configured")

    iat = int(time.time()) - 30
    exp = iat + 86400  # 24 hours expiry
    
    payload = {
        "appKey": ZOOM_SDK_KEY,
        "mn": meeting_number,
        "role": role,
        "iat": iat,
        "exp": exp,
        "tokenExp": exp
    }
    
    return jwt.encode(payload, ZOOM_SDK_SECRET, algorithm="HS256")

def generate_sdk_auth_jwt() -> str:
    if ZOOM_SDK_KEY.startswith("YOUR_") or ZOOM_SDK_SECRET.startswith("YOUR_"):
        raise HTTPException(status_code=503, detail="Zoom SDK credentials are not configured")

    iat = int(time.time()) - 30
    exp = iat + 86400
    payload = {
        "appKey": ZOOM_SDK_KEY,
        "iat": iat,
        "exp": exp,
        "tokenExp": exp
    }

    return jwt.encode(payload, ZOOM_SDK_SECRET, algorithm="HS256")

def get_zak_token(host_user_id: str) -> str:
    auth_url = f"https://zoom.us/oauth/token?grant_type=account_credentials&account_id={ZOOM_SERVER_ACCOUNT_ID}"
    response = requests.post(auth_url, auth=(ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET))
    if response.status_code != 200:
        raise HTTPException(status_code=500, detail="Failed to authenticate with Zoom API")
    
    access_token = response.json().get("access_token")
    
    zak_url = f"https://api.zoom.us/v2/users/{host_user_id}/token?type=zak"
    headers = {"Authorization": f"Bearer {access_token}"}
    zak_response = requests.get(zak_url, headers=headers)
    
    if zak_response.status_code != 200:
        raise HTTPException(status_code=500, detail="Failed to fetch ZAK token from Zoom API")
        
    return zak_response.json().get("token")

class LoginRequest(BaseModel):
    user_id: str
    password: str

class ChangePasswordRequest(BaseModel):
    user_id: str
    old_password: str
    new_password: str

class ZoomHostRequest(BaseModel):
    meeting_number: str
    host_user_id: str

class ZoomJoinRequest(BaseModel):
    meeting_number: str
    display_name: str


class DashboardSignupRequest(BaseModel):
    name: str
    username: str
    password: str


class DashboardLoginRequest(BaseModel):
    username: str
    password: str


class DashboardCreateAccountRequest(BaseModel):
    name: str
    username: str
    password: str
    coins: int


class DashboardUpdateAccountRequest(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    confirm_password: Optional[str] = None


class DashboardAddCoinsRequest(BaseModel):
    amount: int


class DashboardResetPasswordRequest(BaseModel):
    password: str
    confirm_password: str


def normalize_username(username: str) -> str:
    normalized = username.strip().lower()
    if not normalized:
        raise HTTPException(status_code=400, detail="Username is required")
    if len(normalized) < 3:
        raise HTTPException(status_code=400, detail="Username must be at least 3 characters")
    return normalized


def validate_name(name: str) -> str:
    normalized = name.strip()
    if not normalized:
        raise HTTPException(status_code=400, detail="Name is required")
    return normalized


def validate_password(password: str) -> str:
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    return password


def create_dashboard_token(account: DashboardAccountModel) -> str:
    payload = {
        "sub": account.username,
        "role": account.role,
        "exp": datetime.utcnow() + timedelta(minutes=dashboard_token_minutes),
    }
    return jwt.encode(payload, dashboard_jwt_secret, algorithm="HS256")


def dashboard_account_payload(
    account: DashboardAccountModel,
    balance: int,
    coin_expires_at: Optional[datetime],
    include_password: bool = False,
) -> dict:
    payload = {
        "id": account.id,
        "name": account.name,
        "username": account.username,
        "role": account.role,
        "coins": balance,
        "coinExpiresAt": (
            coin_expires_at.isoformat() if coin_expires_at is not None else None
        ),
        "createdAt": account.created_at.isoformat(),
    }
    if include_password:
        payload["password"] = account.password_plain
    return payload


def active_coin_balance(db: Session, account_id: int) -> int:
    now = datetime.utcnow()
    return (
        db.query(CoinGrantModel)
        .filter(
            CoinGrantModel.recipient_id == account_id,
            CoinGrantModel.remaining > 0,
            or_(
                CoinGrantModel.expires_at.is_(None),
                CoinGrantModel.expires_at > now,
            ),
        )
        .with_entities(CoinGrantModel.remaining)
        .all()
    )


def coin_balance(db: Session, account_id: int) -> int:
    rows = active_coin_balance(db, account_id)
    return sum(row.remaining for row in rows)


def coin_expiry(db: Session, account_id: int) -> Optional[datetime]:
    now = datetime.utcnow()
    expiry = (
        db.query(CoinGrantModel.expires_at)
        .filter(
            CoinGrantModel.recipient_id == account_id,
            CoinGrantModel.remaining > 0,
            or_(
                CoinGrantModel.expires_at.is_(None),
                CoinGrantModel.expires_at > now,
            ),
        )
        .order_by(CoinGrantModel.expires_at.asc())
        .first()
    )
    return expiry.expires_at if expiry is not None else None


def grant_coins(
    db: Session,
    recipient_id: int,
    issuer_id: Optional[int],
    amount: int,
    unlimited: bool = False,
) -> None:
    now = datetime.utcnow()
    db.add(
        CoinGrantModel(
            recipient_id=recipient_id,
            issuer_id=issuer_id,
            amount=amount,
            remaining=amount,
            issued_at=now,
            expires_at=None if unlimited else now + timedelta(days=30),
        )
    )


def deduct_coins(db: Session, account_id: int, amount: int) -> None:
    if amount <= 0:
        return

    now = datetime.utcnow()
    grants = (
        db.query(CoinGrantModel)
        .filter(
            CoinGrantModel.recipient_id == account_id,
            CoinGrantModel.remaining > 0,
            or_(
                CoinGrantModel.expires_at.is_(None),
                CoinGrantModel.expires_at > now,
            ),
        )
        .order_by(CoinGrantModel.issued_at.asc(), CoinGrantModel.id.asc())
        .with_for_update()
        .all()
    )

    available = sum(grant.remaining for grant in grants)
    if available < amount:
        raise HTTPException(status_code=400, detail="Not enough coins")

    remaining_to_deduct = amount
    for grant in grants:
        if remaining_to_deduct == 0:
            break
        deduction = min(grant.remaining, remaining_to_deduct)
        grant.remaining -= deduction
        remaining_to_deduct -= deduction


def get_dashboard_account(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(dashboard_bearer),
    db: Session = Depends(get_db),
) -> DashboardAccountModel:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            dashboard_jwt_secret,
            algorithms=["HS256"],
        )
        username = payload.get("sub")
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    account = (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.username == username)
        .first()
    )
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account no longer exists",
        )
    return account


def seed_dashboard_superadmin(db: Session) -> None:
    if os.getenv("DASHBOARD_SEED_SUPERADMIN", "false").lower() != "true":
        return

    username = normalize_username(
        os.getenv("DASHBOARD_SUPERADMIN_USERNAME", "superadmin")
    )
    password = os.getenv("DASHBOARD_SUPERADMIN_PASSWORD")
    if not password:
        return

    existing = (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.username == username)
        .first()
    )
    if existing is not None:
        if verify_password(password, existing.password_hash):
            existing.password_plain = password
            if existing.role == "superadmin":
                db.query(CoinGrantModel).filter(
                    CoinGrantModel.recipient_id == existing.id
                ).update(
                    {CoinGrantModel.expires_at: None},
                    synchronize_session=False,
                )
            db.commit()
        return

    account = DashboardAccountModel(
        name=validate_name(
            os.getenv("DASHBOARD_SUPERADMIN_NAME", "Super Admin")
        ),
        username=username,
        password_hash=hash_password(validate_password(password)),
        password_plain=password,
        role="superadmin",
    )
    db.add(account)
    db.flush()

    initial_coins = int(os.getenv("DASHBOARD_SUPERADMIN_COINS", "1000"))
    if initial_coins > 0:
        grant_coins(db, account.id, None, initial_coins, unlimited=True)
    db.commit()


def create_dashboard_account(
    db: Session,
    data: DashboardCreateAccountRequest,
    role: str,
    issuer: Optional[DashboardAccountModel] = None,
) -> DashboardAccountModel:
    name = validate_name(data.name)
    username = normalize_username(data.username)
    password = validate_password(data.password)

    if data.coins < 0:
        raise HTTPException(status_code=400, detail="Coins cannot be negative")

    if (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.username == username)
        .first()
        is not None
    ):
        raise HTTPException(
            status_code=409,
            detail="Same username is invalid. Please use a different username.",
        )

    account = DashboardAccountModel(
        name=name,
        username=username,
        password_hash=hash_password(password),
        password_plain=password,
        role=role,
        created_by_id=issuer.id if issuer is not None else None,
    )

    try:
        db.add(account)
        db.flush()

        if data.coins > 0:
            if issuer is None:
                raise HTTPException(
                    status_code=400,
                    detail="Coins require an issuing account",
                )
            deduct_coins(db, issuer.id, data.coins)
            grant_coins(db, account.id, issuer.id, data.coins)

        db.commit()
        db.refresh(account)
        return account
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Same username is invalid. Please use a different username.",
        )
    except HTTPException:
        db.rollback()
        raise

@app.on_event("startup")
def startup_event():
    db = next(get_db())
    try:
        seed_dashboard_superadmin(db)

        user = db.query(UserModel).filter(UserModel.user_id == "Jk60").first()
        if not user:
            default_user = UserModel(
                user_id="Jk60",
                password=hash_password("60"),
                welcome="Welcome, Cgh",
                expiry="Account will expire in : 1 days"
            )
            db.add(default_user)
            db.commit()

        stream_count = db.query(StreamModel).count()
        if stream_count == 0:
            db.add(StreamModel(
                name="All in 1", 
                status="active", 
                url="https://example.com/stream1.m3u8",
                meeting_no="1234567890",
                password="123"
            ))
            db.add(StreamModel(
                name="All in 3", 
                status="active", 
                url="https://example.com/stream3.m3u8",
                meeting_no="0987654321",
                password="321"
            ))
            db.commit()
    finally:
        db.close()

@app.post("/api/login")
def login(data: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(UserModel).filter(UserModel.user_id == data.user_id).first()
    if not user or not verify_password(data.password, user.password):
        raise HTTPException(status_code=401, detail="Invalid User ID or Password")
    return {
        "status": "success",
        "message": "Login Successful",
        "welcome": user.welcome,
        "expiry": user.expiry
    }

@app.get("/api/streams")
def get_streams(db: Session = Depends(get_db)):
    streams = db.query(StreamModel).all()
    stream_list = [{
        "id": str(s.id), 
        "name": s.name, 
        "status": s.status, 
        "url": s.url,
        "meeting_no": s.meeting_no,
        "password": s.password
    } for s in streams]
    return {"streams": stream_list}

@app.post("/api/change-password")
def change_password(data: ChangePasswordRequest, db: Session = Depends(get_db)):
    user = db.query(UserModel).filter(UserModel.user_id == data.user_id).first()
    if not user or not verify_password(data.old_password, user.password):
        raise HTTPException(status_code=400, detail="Old password didn't match")
    
    user.password = hash_password(data.new_password)
    db.commit()
    return {"status": "success", "message": "Password changed successfully"}


@app.post("/api/dashboard/signup")
def dashboard_signup(
    data: DashboardSignupRequest,
    db: Session = Depends(get_db),
):
    account = create_dashboard_account(
        db,
        DashboardCreateAccountRequest(
            name=data.name,
            username=data.username,
            password=data.password,
            coins=0,
        ),
        role="client",
    )
    return {
        "token": create_dashboard_token(account),
        "account": dashboard_account_payload(
            account,
            coin_balance(db, account.id),
            coin_expiry(db, account.id),
        ),
    }


@app.post("/api/dashboard/login")
def dashboard_login(
    data: DashboardLoginRequest,
    db: Session = Depends(get_db),
):
    username = normalize_username(data.username)
    account = (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.username == username)
        .first()
    )
    if account is None or not verify_password(data.password, account.password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    return {
        "token": create_dashboard_token(account),
        "account": dashboard_account_payload(
            account,
            coin_balance(db, account.id),
            coin_expiry(db, account.id),
        ),
    }


@app.get("/api/dashboard/me")
def dashboard_me(
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    return {
        "account": dashboard_account_payload(
            account,
            coin_balance(db, account.id),
            coin_expiry(db, account.id),
        )
    }


@app.post("/api/dashboard/add-coins")
def dashboard_add_coins(
    data: DashboardAddCoinsRequest,
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    if account.role != "superadmin":
        raise HTTPException(
            status_code=403,
            detail="Only superadmin can add coins",
        )
    if data.amount <= 0:
        raise HTTPException(status_code=400, detail="Coins must be greater than zero")

    grant_coins(db, account.id, None, data.amount, unlimited=True)
    db.commit()
    return {
        "balance": coin_balance(db, account.id),
    }


@app.patch("/api/dashboard/account")
def dashboard_update_account(
    data: DashboardUpdateAccountRequest,
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    if account.role != "superadmin":
        raise HTTPException(
            status_code=403,
            detail="Only superadmin can edit account settings",
        )

    if data.password is not None and data.password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords don't match.")

    if data.username is None and data.password is None:
        raise HTTPException(status_code=400, detail="Nothing to update")

    if data.username is not None:
        account.username = normalize_username(data.username)
    if data.password is not None:
        account.password_hash = hash_password(validate_password(data.password))
        account.password_plain = data.password

    try:
        db.commit()
        db.refresh(account)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Same username is invalid. Please use a different username.",
        )

    return {
        "token": create_dashboard_token(account),
        "account": dashboard_account_payload(
            account,
            coin_balance(db, account.id),
            coin_expiry(db, account.id),
        ),
    }


@app.patch("/api/dashboard/accounts/{target_id}/password")
def dashboard_update_managed_password(
    target_id: int,
    data: DashboardResetPasswordRequest,
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    if account.role not in ("superadmin", "admin"):
        raise HTTPException(
            status_code=403,
            detail="Only superadmins and admins can edit account passwords",
        )

    target = (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.id == target_id)
        .first()
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Account not found")

    if account.role == "superadmin":
        if target.role not in ("admin", "client"):
            raise HTTPException(
                status_code=403,
                detail="Use Edit account settings to change your own password",
            )
    elif account.role == "admin":
        if target.role != "client" or target.created_by_id != account.id:
            raise HTTPException(
                status_code=403,
                detail="You can only edit passwords for your own clients",
            )

    if data.password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Passwords don't match.")

    password = validate_password(data.password)
    target.password_hash = hash_password(password)
    target.password_plain = password
    db.commit()
    db.refresh(target)

    return {
        "account": dashboard_account_payload(
            target,
            coin_balance(db, target.id),
            coin_expiry(db, target.id),
            include_password=True,
        )
    }


@app.post("/api/dashboard/accounts/admin")
def dashboard_create_admin(
    data: DashboardCreateAccountRequest,
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    if account.role != "superadmin":
        raise HTTPException(status_code=403, detail="Only superadmin can create admins")

    created = create_dashboard_account(db, data, role="admin", issuer=account)
    return {
        "account": dashboard_account_payload(
            created,
            coin_balance(db, created.id),
            coin_expiry(db, created.id),
        ),
        "balance": coin_balance(db, account.id),
    }


@app.post("/api/dashboard/accounts/client")
def dashboard_create_client(
    data: DashboardCreateAccountRequest,
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    if account.role not in ("superadmin", "admin"):
        raise HTTPException(status_code=403, detail="Only admins can create clients")

    created = create_dashboard_account(db, data, role="client", issuer=account)
    return {
        "account": dashboard_account_payload(
            created,
            coin_balance(db, created.id),
            coin_expiry(db, created.id),
        ),
        "balance": coin_balance(db, account.id),
    }


@app.get("/api/dashboard/meeting-management")
def dashboard_meeting_management(
    account: DashboardAccountModel = Depends(get_dashboard_account),
    db: Session = Depends(get_db),
):
    if account.role == "client":
        raise HTTPException(
            status_code=403,
            detail="Clients do not have access to meeting management",
        )

    balance = coin_balance(db, account.id)

    if account.role == "superadmin":
        admins = (
            db.query(DashboardAccountModel)
            .filter(DashboardAccountModel.role == "admin")
            .order_by(DashboardAccountModel.created_at.desc())
            .all()
        )
        admin_ids = [admin.id for admin in admins]
        superadmin_clients = (
            db.query(DashboardAccountModel)
            .filter(
                DashboardAccountModel.role == "client",
                DashboardAccountModel.created_by_id == account.id,
            )
            .order_by(DashboardAccountModel.created_at.desc())
            .all()
        )
        admin_clients = (
            db.query(DashboardAccountModel)
            .filter(
                DashboardAccountModel.role == "client",
                DashboardAccountModel.created_by_id.in_(admin_ids),
            )
            .order_by(DashboardAccountModel.created_at.desc())
            .all()
            if admin_ids
            else []
        )
        return {
            "role": account.role,
            "balance": balance,
            "admins": [
                dashboard_account_payload(
                    admin,
                    coin_balance(db, admin.id),
                    coin_expiry(db, admin.id),
                    include_password=True,
                )
                for admin in admins
            ],
            "superadminClients": [
                dashboard_account_payload(
                    client,
                    coin_balance(db, client.id),
                    coin_expiry(db, client.id),
                    include_password=True,
                )
                for client in superadmin_clients
            ],
            "adminClients": [
                dashboard_account_payload(
                    client,
                    coin_balance(db, client.id),
                    coin_expiry(db, client.id),
                    include_password=True,
                )
                for client in admin_clients
            ],
        }

    if account.role == "admin":
        clients = (
            db.query(DashboardAccountModel)
            .filter(
                DashboardAccountModel.role == "client",
                DashboardAccountModel.created_by_id == account.id,
            )
            .order_by(DashboardAccountModel.created_at.desc())
            .all()
        )
        return {
            "role": account.role,
            "balance": balance,
            "clients": [
                dashboard_account_payload(
                    client,
                    coin_balance(db, client.id),
                    coin_expiry(db, client.id),
                    include_password=True,
                )
                for client in clients
            ],
        }

    superadmins = (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.role == "superadmin")
        .all()
    )
    admins = (
        db.query(DashboardAccountModel)
        .filter(DashboardAccountModel.role == "admin")
        .all()
    )
    superadmin_ids = [item.id for item in superadmins]
    admin_ids = [item.id for item in admins]
    superadmin_clients = (
        db.query(DashboardAccountModel)
        .filter(
            DashboardAccountModel.role == "client",
            DashboardAccountModel.created_by_id.in_(superadmin_ids),
        )
        .order_by(DashboardAccountModel.created_at.desc())
        .all()
        if superadmin_ids
        else []
    )
    admin_clients = (
        db.query(DashboardAccountModel)
        .filter(
            DashboardAccountModel.role == "client",
            DashboardAccountModel.created_by_id.in_(admin_ids),
        )
        .order_by(DashboardAccountModel.created_at.desc())
        .all()
        if admin_ids
        else []
    )
    return {
        "role": account.role,
        "balance": balance,
        "superadminClients": [
            dashboard_account_payload(
                client,
                coin_balance(db, client.id),
                coin_expiry(db, client.id),
                include_password=True,
            )
            for client in superadmin_clients
        ],
        "adminClients": [
            dashboard_account_payload(
                client,
                coin_balance(db, client.id),
                coin_expiry(db, client.id),
                include_password=True,
            )
            for client in admin_clients
        ],
    }

@app.post("/api/zoom/host-credentials")
def host_credentials(data: ZoomHostRequest):
    sdk_jwt = generate_sdk_jwt(data.meeting_number, role=1)
    zak_token = get_zak_token(data.host_user_id)
    return {
        "meetingNumber": data.meeting_number,
        "sdkJwt": sdk_jwt,
        "zakToken": zak_token
    }

@app.post("/api/zoom/join-credentials")
def join_credentials(data: ZoomJoinRequest):
    sdk_jwt = generate_sdk_jwt(data.meeting_number, role=0)
    return {
        "meetingNumber": data.meeting_number,
        "sdkJwt": sdk_jwt,
        "displayName": data.display_name
    }

@app.get("/api/zoom/sdk-auth")
def sdk_auth():
    return {"sdkJwt": generate_sdk_auth_jwt()}


dashboard_directory = Path(__file__).resolve().parent.parent / "dashboard"
app.mount(
    "/dashboard",
    StaticFiles(directory=str(dashboard_directory), html=True),
    name="dashboard",
)
