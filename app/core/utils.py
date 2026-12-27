import re

def slugify_code(raw: str, error_msg: str = "Код должен содержать латинские буквы или цифры") -> str:
    """Приводит системный код (code) к безопасному виду: строчные латинские буквы, цифры и '_'."""
    clean = re.sub(r"[^a-z0-9_]", "_", str(raw or "").strip().lower()).strip("_")
    if not clean:
        raise ValueError(error_msg)
    return clean

def sanitize_ident(raw: str, fallback: str = "") -> str:
    """Очищает имя колонки или таблицы для безопасной подстановки в SQL."""
    clean = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_]", "_", str(raw or "").strip().lower()).strip("_")
    return clean or fallback