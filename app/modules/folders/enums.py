from enum import StrEnum

class FolderScope(StrEnum):
    PIPELINES = "pipelines"
    DATASETS = "datasets"
    DICTIONARIES = "dictionaries"

FOLDER_SCOPE_LABELS: dict[FolderScope, str] = {
    FolderScope.PIPELINES: "Отчеты и пайплайны",
    FolderScope.DATASETS: "Источники данных (Датасеты)",
    FolderScope.DICTIONARIES: "Справочники",
}