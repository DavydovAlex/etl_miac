from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import BaseModel

ModelT = TypeVar("ModelT", bound=BaseModel)


class BaseRepository(Generic[ModelT]):
    """Базовый репозиторий с типовыми CRUD-операциями для моделей портала."""

    def __init__(self, model: type[ModelT], not_found_msg: str = "Объект не найден"):
        self.model = model
        self.not_found_msg = not_found_msg

    def get_or_raise(self, db: Session, obj_id: int) -> ModelT:
        obj = db.get(self.model, obj_id)
        if not obj:
            raise LookupError(self.not_found_msg)
        return obj

    def exists_by_field(self, db: Session, field_name: str, value: object) -> bool:
        column = getattr(self.model, field_name)
        return db.scalar(select(self.model.id).where(column == value)) is not None

    def delete_by_id(self, db: Session, obj_id: int, commit: bool = True) -> None:
        obj = self.get_or_raise(db, obj_id)
        db.delete(obj)
        if commit:
            db.commit()