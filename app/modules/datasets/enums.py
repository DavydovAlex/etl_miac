from enum import StrEnum

class DbType(StrEnum):
    ORACLE = "oracle"
    POSTGRES = "postgres"

DB_TYPE_LABELS: dict[DbType, str] = {
    DbType.ORACLE: "Oracle Database (oracledb)",
    DbType.POSTGRES: "PostgreSQL (psycopg)",
}

class OracleConnectType(StrEnum):
    SERVICE_NAME = "service_name"
    SID = "sid"

class OracleServerMode(StrEnum):
    DEDICATED = "dedicated"
    SHARED = "shared"
    POOLED = "pooled"

class DatasetKind(StrEnum):
    DB_QUERY = "db_query"
    DICTIONARY = "dictionary"
    FILE_UPLOAD = "file_upload"
    PYTHON = "python"

DATASET_KIND_LABELS: dict[DatasetKind, str] = {
    DatasetKind.DB_QUERY: "SQL-запрос к внешней БД",
    DatasetKind.DICTIONARY: "Справочник портала (загружаемый файл)",
    DatasetKind.FILE_UPLOAD: "Файл от пользователя при запуске (.xlsx / .csv)",
    DatasetKind.PYTHON: "Python-сборщик (BaseCollector)",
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

class ColumnDataType(StrEnum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    DATE = "date"
    DATETIME = "datetime"
    BOOL = "bool"

COLUMN_DATA_TYPE_LABELS: dict[ColumnDataType, str] = {
    ColumnDataType.STRING: "Строка (TEXT)",
    ColumnDataType.INT: "Целое число (BIGINT)",
    ColumnDataType.FLOAT: "Дробное число (NUMERIC)",
    ColumnDataType.DATE: "Дата (DATE)",
    ColumnDataType.DATETIME: "Дата и время (TIMESTAMP)",
    ColumnDataType.BOOL: "Логический (BOOLEAN)",
}
