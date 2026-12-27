from enum import StrEnum

class StepType(StrEnum):
    DATASET = "dataset"   # Чтение из зарегистрированного Dataset (SQL / Справочник / Файл / Python)
    SQL = "sql"           # SQL-трансформация в PostgreSQL внутри схемы run_{id}
    PYTHON = "python"     # Запуск Python-трансформера (BaseTransformer)
    DATAMART_WRITE = "datamart_write"

STEP_TYPE_LABELS: dict[StepType, str] = {
    StepType.DATASET: "Датасет (БД / Справочник / Файл / Парсер)",
    StepType.SQL: "SQL-обработка в PostgreSQL (JOIN / Фильтрация)",
    StepType.PYTHON: "Python-обработчик (сложная логика)",
    StepType.DATAMART_WRITE: "Записать в витрину (схема datamarts)",

}

class BindingSourceMode(StrEnum):
    MANUAL = "manual"
    FROM_STEP_PARAM = "from_step_param"
    FROM_STEP_ROWS = "from_step_rows"

BINDING_MODE_LABELS: dict[BindingSourceMode, str] = {
    BindingSourceMode.MANUAL: "Ввод пользователем при запуске",
    BindingSourceMode.FROM_STEP_PARAM: "Совпадает с параметром предыдущего шага",
    BindingSourceMode.FROM_STEP_ROWS: "Построчно / батчами из таблицы предыдущего шага",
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

class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

class DatamartWriteMode(StrEnum):
    REPLACE_SLICE = "replace_slice"
    APPEND = "append"
    REPLACE_ALL = "replace_all"

DATAMART_MODE_LABELS: dict[DatamartWriteMode, str] = {
    DatamartWriteMode.REPLACE_SLICE: "Перезаписать срез по колонке (например, за месяц)",
    DatamartWriteMode.APPEND: "Добавить строки в конец таблицы",
    DatamartWriteMode.REPLACE_ALL: "Полностью перезаписать всю таблицу",
}