from enum import StrEnum

class SystemRole(StrEnum):
    ADMIN = "admin"
    USER = "user"
    DEV_USER = "dev_user"

DEFAULT_ROLES_META: dict[SystemRole, tuple[str, str]] = {
    SystemRole.ADMIN: ("Администратор", "Полный доступ ко всем настройкам, пользователям, ролям и отчетам"),
    SystemRole.USER: ("Пользователь", "Просмотр и запуск доступных отчетов и справочников"),
    SystemRole.DEV_USER: ("Разработчик", "Создание и настройка датасетов, справочников и пайплайнов"),
}

class SystemPermission(StrEnum):
    # Подключения к БД
    DB_VIEW = "db:view"
    DB_MANAGE = "db:manage"

    # Источники данных (Датасеты)
    SOURCE_VIEW = "source:view"
    SOURCE_MANAGE = "source:manage"

    # Справочники
    DICT_VIEW = "dict:view"
    DICT_MANAGE = "dict:manage"

    # Пайплайны (Отчеты)
    PIPELINE_VIEW = "pipeline:view"
    PIPELINE_MANAGE = "pipeline:manage"
    PIPELINE_RUN = "pipeline:run"

    # Мониторинг запусков
    RUN_VIEW_ALL = "run:view_all"
    RUN_CANCEL_ANY = "run:cancel_any"

    # Администрирование
    FOLDER_MANAGE = "folder:manage"
    USER_MANAGE = "user:manage"

# Формат: код_права -> (Название в UI, Группа в админке, Список ролей по умолчанию при первом запуске)
DEFAULT_PERMISSIONS_META: dict[SystemPermission, tuple[str, str, list[SystemRole]]] = {
    SystemPermission.DB_VIEW: ("Просмотр подключений к БД", "Инфраструктура", [SystemRole.DEV_USER]),
    SystemPermission.DB_MANAGE: ("Управление подключениями к БД", "Инфраструктура", []),
    SystemPermission.SOURCE_VIEW: ("Просмотр датасетов", "Источники данных", [SystemRole.DEV_USER]),
    SystemPermission.SOURCE_MANAGE: ("Создание и настройка датасетов", "Источники данных", [SystemRole.DEV_USER]),
    SystemPermission.DICT_VIEW: ("Просмотр справочников", "Справочники", [SystemRole.USER, SystemRole.DEV_USER]),
    SystemPermission.DICT_MANAGE: ("Загрузка и редактирование справочников", "Справочники", [SystemRole.DEV_USER]),
    SystemPermission.PIPELINE_VIEW: ("Просмотр пайплайнов", "Пайплайны", [SystemRole.USER, SystemRole.DEV_USER]),
    SystemPermission.PIPELINE_MANAGE: ("Конструктор и настройка пайплайнов", "Пайплайны", [SystemRole.DEV_USER]),
    SystemPermission.PIPELINE_RUN: ("Запуск пайплайнов", "Пайплайны", [SystemRole.USER, SystemRole.DEV_USER]),
    SystemPermission.RUN_VIEW_ALL: ("Просмотр запусков всех пользователей", "Мониторинг", [SystemRole.DEV_USER]),
    SystemPermission.RUN_CANCEL_ANY: ("Отмена любых запусков в очереди", "Мониторинг", []),
    SystemPermission.FOLDER_MANAGE: ("Управление папками каталога", "Администрирование", [SystemRole.DEV_USER]),
    SystemPermission.USER_MANAGE: ("Управление пользователями и ролями", "Администрирование", []),
}