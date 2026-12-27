from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.folders.enums import FolderScope
from app.modules.folders.models import Folder


class FolderServiceError(ValueError):
    pass


@dataclass
class FolderNode:
    folder: Folder
    children: list["FolderNode"] = field(default_factory=list)


def list_folders(db: Session, scope: FolderScope | str | None = None) -> list[Folder]:
    stmt = select(Folder).order_by(Folder.sort_order, Folder.name)
    if scope is not None:
        stmt = stmt.where(Folder.scope == scope)
    return list(db.scalars(stmt).all())


def build_folder_tree(all_folders: list[Folder]) -> list[FolderNode]:
    """Строит иерархическое дерево папок."""
    nodes_by_id = {f.id: FolderNode(folder=f) for f in all_folders}
    roots: list[FolderNode] = []

    for f in all_folders:
        node = nodes_by_id[f.id]
        if f.parent_id and f.parent_id in nodes_by_id:
            nodes_by_id[f.parent_id].children.append(node)
        else:
            roots.append(node)

    return roots


def get_tree(db: Session, scope: FolderScope | str = FolderScope.PIPELINES) -> list[FolderNode]:
    return build_folder_tree(list_folders(db, scope=scope))


def flatten_tree_options(nodes: list[FolderNode], prefix: str = "") -> list[tuple[int, str]]:
    """Плоский список (id, 'Родитель / Дочерняя') для выпадающих списков <select>."""
    result: list[tuple[int, str]] = []
    for node in nodes:
        label = f"{prefix}{node.folder.name}"
        result.append((node.folder.id, label))
        result.extend(flatten_tree_options(node.children, prefix=f"{label} / "))
    return result


def get_folder(db: Session, folder_id: int) -> Folder:
    folder = db.get(Folder, folder_id)
    if not folder:
        raise LookupError("Папка не найдена")
    return folder


def create_folder(
    db: Session,
    name: str,
    scope: FolderScope | str = FolderScope.PIPELINES,
    parent_id: int | None = None,
    sort_order: int = 0,
) -> Folder:
    clean_name = name.strip()
    if not clean_name:
        raise FolderServiceError("Название папки не может быть пустым")

    if parent_id is not None:
        parent = db.get(Folder, parent_id)
        if not parent:
            raise FolderServiceError("Родительская папка не найдена")
        scope = parent.scope

    folder = Folder(
        scope=scope,
        name=clean_name,
        parent_id=parent_id,
        sort_order=sort_order,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder


def delete_folder(db: Session, folder_id: int) -> None:
    folder = get_folder(db, folder_id)
    db.delete(folder)
    db.commit()
