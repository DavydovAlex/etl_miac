from dataclasses import dataclass, field
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.database import DbSession
from app.dependencies import AdminUser, CurrentUser
from app.models.auth import Role, User
from app.models.catalog import Folder

router = APIRouter(tags=["folders"])
templates = Jinja2Templates(directory="app/templates")

@dataclass
class FolderNode:
    folder: Folder
    children: list["FolderNode"] = field(default_factory=list)

def build_folder_tree(all_folders: list[Folder], user: User) -> list[FolderNode]:
    """Строит дерево папок с учетом ролей пользователя"""
    user_role_ids = {r.id for r in user.roles}
    nodes_by_id = {f.id: FolderNode(folder=f) for f in all_folders}
    roots: list[FolderNode] = []

    for f in all_folders:
        node = nodes_by_id[f.id]
        if f.parent_id and f.parent_id in nodes_by_id:
            nodes_by_id[f.parent_id].children.append(node)
        else:
            roots.append(node)

    if user.is_admin:
        return roots

    def filter_accessible(node: FolderNode) -> FolderNode | None:
        folder_role_ids = {r.id for r in node.folder.roles}
        # Доступ есть, если у папки не заданы ограничения по ролям или есть пересечение с ролями пользователя
        has_direct_access = not folder_role_ids or bool(folder_role_ids & user_role_ids)
        accessible_children = [
            child for c in node.children if (child := filter_accessible(c)) is not None
        ]
        if has_direct_access or accessible_children:
            return FolderNode(folder=node.folder, children=accessible_children)
        return None

    return [res for r in roots if (res := filter_accessible(r)) is not None]

def flatten_tree_options(nodes: list[FolderNode], prefix: str = "") -> list[tuple[int, str]]:
    """Плоский список (id, 'Родитель / Дочерняя') для выпадающих списков <select>"""
    result: list[tuple[int, str]] = []
    for node in nodes:
        label = f"{prefix}{node.folder.name}"
        result.append((node.folder.id, label))
        result.extend(flatten_tree_options(node.children, prefix=f"{label} / "))
    return result

@router.get("/folders/{folder_id}/content", response_class=HTMLResponse)
def folder_content_partial(
    folder_id: int,
    request: Request,
    db: DbSession,
    user: CurrentUser,
):
    folder = db.get(Folder, folder_id)
    if not folder:
        raise HTTPException(status_code=404, detail="Папка не найдена")

    # Проверка прав доступа
    if not user.is_admin and folder.roles:
        user_role_ids = {r.id for r in user.roles}
        if not ({r.id for r in folder.roles} & user_role_ids):
            raise HTTPException(status_code=403, detail="Нет доступа к этой папке")

    return templates.TemplateResponse(
        request,
        "partials/folder_content.html",
        {"user": user, "folder": folder},
    )

# --- Администрирование папок ---

@router.get("/admin/folders", response_class=HTMLResponse)
def admin_folders_page(
    request: Request,
    db: DbSession,
    current_user: AdminUser,
):
    all_folders = list(db.scalars(select(Folder).order_by(Folder.sort_order, Folder.name)).all())
    roles = list(db.scalars(select(Role).order_by(Role.id)).all())
    tree = build_folder_tree(all_folders, current_user)
    folder_options = flatten_tree_options(tree)

    return templates.TemplateResponse(
        request,
        "admin/folders.html",
        {
            "user": current_user,
            "all_folders": all_folders,
            "tree": tree,
            "folder_options": folder_options,
            "roles": roles,
        },
    )

@router.post("/admin/folders/create")
def create_folder(
    db: DbSession,
    current_user: AdminUser,
    name: str = Form(...),
    parent_id: str = Form(default=""),
    sort_order: int = Form(default=0),
    role_ids: list[int] = Form(default=[]),
):
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Название папки не может быть пустым")

    parsed_parent_id = int(parent_id) if parent_id.strip() else None
    roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids))).all()) if role_ids else []

    folder = Folder(
        name=clean_name,
        parent_id=parsed_parent_id,
        sort_order=sort_order,
        roles=roles,
    )
    db.add(folder)
    db.commit()
    return RedirectResponse(url="/admin/folders", status_code=303)

@router.post("/admin/folders/{folder_id}/roles")
def update_folder_roles(
    folder_id: int,
    db: DbSession,
    current_user: AdminUser,
    role_ids: list[int] = Form(default=[]),
):
    folder = db.get(Folder, folder_id)
    if not folder:
        raise HTTPException(status_code=404, detail="Папка не найдена")

    folder.roles = list(db.scalars(select(Role).where(Role.id.in_(role_ids))).all()) if role_ids else []
    db.commit()
    return RedirectResponse(url="/admin/folders", status_code=303)

@router.post("/admin/folders/{folder_id}/delete")
def delete_folder(
    folder_id: int,
    db: DbSession,
    current_user: AdminUser,
):
    folder = db.get(Folder, folder_id)
    if not folder:
        raise HTTPException(status_code=404, detail="Папка не найдена")

    db.delete(folder)
    db.commit()
    return RedirectResponse(url="/admin/folders", status_code=303)