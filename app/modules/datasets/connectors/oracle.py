import os
import threading
import oracledb

from app.core.config import settings
from app.core.security import decrypt_secret
from app.modules.datasets.enums import OracleConnectType
from app.modules.datasets.models import DbConnection

_thick_lock = threading.Lock()
_thick_initialized = False

def ensure_oracle_thick_mode() -> None:
    """Однократно инициализирует Oracle Instant Client (Thick mode)."""
    global _thick_initialized
    if _thick_initialized:
        return
    with _thick_lock:
        if not _thick_initialized:
            client_dir = settings.ORACLE_CLIENT_DIR
            if client_dir and os.path.isdir(client_dir):
                oracledb.init_oracle_client(lib_dir=client_dir)
            _thick_initialized = True


def open_oracle_connection(conn: DbConnection) -> oracledb.Connection:
    """Открывает соединение с Oracle с учетом SID/Service Name и режима DEDICATED."""
    ensure_oracle_thick_mode()
    password = decrypt_secret(conn.encrypted_password)

    params_kwargs: dict = {
        "user": conn.username,
        "password": password,
        "host": conn.host,
        "port": conn.port,
    }

    if conn.connect_identifier_type == OracleConnectType.SID:
        params_kwargs["sid"] = conn.service_name
    else:
        params_kwargs["service_name"] = conn.service_name

    if conn.server_mode:
        params_kwargs["server_type"] = conn.server_mode.lower()  # dedicated | shared | pooled

    connect_params = oracledb.ConnectParams(**params_kwargs)
    ora_conn = oracledb.connect(params=connect_params)
    ora_conn.call_timeout = conn.query_timeout_sec * 1000
    return ora_conn
