import secrets
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.config import settings
from app.models.auth import User, UserSession

password_hash = PasswordHash.recommended()

def hash_password(password: str) -> str:
    return password_hash.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash.verify(plain_password, hashed_password)

def create_user_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(48)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=settings.SESSION_EXPIRE_HOURS)
    session = UserSession(token=token, user_id=user.id, expires_at=expires_at)
    db.add(session)
    db.commit()
    return token

def _get_fernet() -> Fernet:
    return Fernet(settings.DB_ENCRYPTION_KEY.encode())

def encrypt_secret(plain_text: str) -> str:
    return _get_fernet().encrypt(plain_text.encode()).decode()

def decrypt_secret(encrypted_text: str) -> str:
    return _get_fernet().decrypt(encrypted_text.encode()).decode()