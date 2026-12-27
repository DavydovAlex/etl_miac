from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URL: str
    DB_ENCRYPTION_KEY: str
    INITIAL_ADMIN_USER: str
    INITIAL_ADMIN_PASSWORD: str


    STORAGE_ROOT: str = "/storage"
    SESSION_EXPIRE_HOURS: int = 24 * 7

    ORACLE_CLIENT_DIR: str | None = "/opt/oracle/instantclient_21_9"

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()