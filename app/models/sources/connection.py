from sqlalchemy import Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.enums import DbType
from app.models.base import BaseModel


class DbConnection(BaseModel):
    __tablename__ = "db_connections"

    name: Mapped[str] = mapped_column(String(150), unique=True)
    db_type: Mapped[str] = mapped_column(String(30), default=DbType.ORACLE)  # oracle | postgres

    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=1521)
    service_name: Mapped[str] = mapped_column(String(150))

    # Специфика Oracle: "service_name" | "sid" и режим "dedicated" | "shared" | "pooled"
    connect_identifier_type: Mapped[str] = mapped_column(String(20), default="service_name")
    server_mode: Mapped[str] = mapped_column(String(20), default="dedicated")

    username: Mapped[str] = mapped_column(String(150))
    encrypted_password: Mapped[str] = mapped_column(Text)

    # Ограничения под внешнюю БД (сессии и таймаут в секундах)
    max_concurrent_sessions: Mapped[int] = mapped_column(Integer, default=2)
    query_timeout_sec: Mapped[int] = mapped_column(Integer, default=5400)