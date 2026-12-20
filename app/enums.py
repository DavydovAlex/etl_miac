from enum import StrEnum

class SystemRole(StrEnum):
    ADMIN = "admin"
    EDITOR = "editor"
    USER = "user"
    DEV_USER = "dev_user"

DEFAULT_ROLES_META: dict[SystemRole, tuple[str, str]] = {
    SystemRole.ADMIN: ("Администратор", "Полный доступ ко всем настройкам и пайплайнам"),
    SystemRole.EDITOR: ("Редактор справочников", "Может обновлять версии справочников"),
    SystemRole.USER: ("Пользователь", "Запуск доступных пайплайнов и скачивание результатов"),
    SystemRole.DEV_USER: ("Пользователь отдела разработки", "Доступ к дополнительным разделам"),
}

class DbType(StrEnum):
    ORACLE = "oracle"
    POSTGRES = "postgres"

DB_TYPE_LABELS: dict[DbType, str] = {
    DbType.ORACLE: "Oracle Database (oracledb)",
    DbType.POSTGRES: "PostgreSQL (psycopg)",
}

class SourceType(StrEnum):
    DB_QUERY = "db_query"           # SQL-запрос к любой подключенной БД (Oracle 1, Oracle 2, PG)
    FILE_UPLOAD = "file_upload"     # Файл от пользователя при запуске
    DICTIONARY = "dictionary"       # Справочник портала
    SELENIUM = "selenium"           # Веб-парсер на Selenium

SOURCE_TYPE_LABELS: dict[SourceType, str] = {
    SourceType.DB_QUERY: "SQL-запрос к внешней БД",
    SourceType.FILE_UPLOAD: "Загрузка файла пользователем (.xlsx / .csv)",
    SourceType.DICTIONARY: "Справочник портала",
    SourceType.SELENIUM: "Веб-парсер (Selenium)",
}

class StepType(StrEnum):
    SOURCE = "source"   # Загрузка из зарегистрированного источника данных
    SQL = "sql"         # SQL-запрос в PostgreSQL внутри схемы run_{id}
    PYTHON = "python"   # Запуск зарегистрированного Python-обработчика

STEP_TYPE_LABELS: dict[StepType, str] = {
    StepType.SOURCE: "Источник данных (БД / Файл / Справочник / Парсер)",
    StepType.SQL: "SQL-обработка в PostgreSQL (JOIN / Фильтрация)",
    StepType.PYTHON: "Python-обработчик (сложная логика)",
}

class ParamType(StrEnum):
    DATE = "date"
    TEXT = "text"
    NUMBER = "number"

PARAM_TYPE_LABELS: dict[ParamType, str] = {
    ParamType.DATE: "Дата (календарь)",
    ParamType.TEXT: "Строка",
    ParamType.NUMBER: "Число",
}

class FieldDataType(StrEnum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    DATE = "date"
    DATETIME = "datetime"
    BOOL = "bool"

FIELD_DATA_TYPE_LABELS: dict[FieldDataType, str] = {
    FieldDataType.STRING: "Строка (TEXT)",
    FieldDataType.INT: "Целое число (BIGINT)",
    FieldDataType.FLOAT: "Дробное число (NUMERIC)",
    FieldDataType.DATE: "Дата (DATE)",
    FieldDataType.DATETIME: "Дата и время (TIMESTAMP)",
    FieldDataType.BOOL: "Логический (BOOLEAN)",
}

class ExportFormat(StrEnum):
    XLSX = "xlsx"
    CSV = "csv"
    PARQUET = "parquet"

EXPORT_FORMAT_LABELS: dict[ExportFormat, str] = {
    ExportFormat.XLSX: "Excel (.xlsx)",
    ExportFormat.CSV: "CSV (.csv, разделитель ;)",
    ExportFormat.PARQUET: "Parquet (.parquet)",
}

class BindingSourceMode(StrEnum):
    MANUAL = "manual"                   # Вводится пользователем на форме запуска
    FROM_STEP_PARAM = "from_step_param" # Берется из параметра предыдущего шага
    FROM_STEP_ROWS = "from_step_rows"   # Подставляется из столбца таблицы предыдущего шага

BINDING_MODE_LABELS: dict[BindingSourceMode, str] = {
    BindingSourceMode.MANUAL: "Ввод пользователем при запуске",
    BindingSourceMode.FROM_STEP_PARAM: "Совпадает с параметром предыдущего шага",
    BindingSourceMode.FROM_STEP_ROWS: "Построчно / батчами из таблицы предыдущего шага",
}