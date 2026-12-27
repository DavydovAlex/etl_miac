from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from app.core.database import DbSession
from app.core.templates import templates
from app.modules.auth.dependencies import CurrentUser, require_perm
from app.modules.auth.enums import SystemPermission
from app.modules.pipelines.services import pipeline_service, run_service

router = APIRouter(prefix="/pipelines", tags=["pipelines-run"])
ViewPipelines = Depends(require_perm(SystemPermission.PIPELINE_VIEW))
RunPipelines = Depends(require_perm(SystemPermission.PIPELINE_RUN))
ViewAllRuns = Depends(require_perm(SystemPermission.RUN_VIEW_ALL))


@router.get("/runs/my", response_class=HTMLResponse, dependencies=[ViewPipelines])
def my_runs_page(request: Request, db: DbSession, user: CurrentUser, status: str = ""):
    return templates.TemplateResponse(
        request,
        "pipelines/runs_list.html",
        {
            "user": user,
            "runs": run_service.list_runs(db, user_id=user.id, status=status, limit=100),
            "queue_positions": run_service.get_queue_positions(db),
            "page_title": "Мои запуски отчетов",
            "poll_url": f"/pipelines/runs/my-table?status={status}",
            "filter_url": "/pipelines/runs/my",
            "selected_status": status,
            "show_user": False,
        },
    )


@router.get("/runs/my-table", response_class=HTMLResponse, dependencies=[ViewPipelines])
def my_runs_partial(request: Request, db: DbSession, user: CurrentUser, status: str = ""):
    return templates.TemplateResponse(
        request,
        "pipelines/_global_runs_table.html",
        {
            "user": user,
            "runs": run_service.list_runs(db, user_id=user.id, status=status, limit=100),
            "queue_positions": run_service.get_queue_positions(db),
            "poll_url": f"/pipelines/runs/my-table?status={status}",
            "show_user": False,
        },
    )


@router.get("/runs/all", response_class=HTMLResponse, dependencies=[ViewAllRuns])
def all_runs_page(request: Request, db: DbSession, user: CurrentUser, status: str = ""):
    return templates.TemplateResponse(
        request,
        "pipelines/runs_list.html",
        {
            "user": user,
            "runs": run_service.list_runs(db, status=status, limit=200),
            "queue_positions": run_service.get_queue_positions(db),
            "page_title": "Все запуски и очередь",
            "poll_url": f"/pipelines/runs/all-table?status={status}",
            "filter_url": "/pipelines/runs/all",
            "selected_status": status,
            "show_user": True,
        },
    )


@router.get("/runs/all-table", response_class=HTMLResponse, dependencies=[ViewAllRuns])
def all_runs_partial(request: Request, db: DbSession, user: CurrentUser, status: str = ""):
    return templates.TemplateResponse(
        request,
        "pipelines/_global_runs_table.html",
        {
            "user": user,
            "runs": run_service.list_runs(db, status=status, limit=200),
            "queue_positions": run_service.get_queue_positions(db),
            "poll_url": f"/pipelines/runs/all-table?status={status}",
            "show_user": True,
        },
    )


@router.get("/{pipeline_id}/run", response_class=HTMLResponse, dependencies=[ViewPipelines])
def pipeline_run_page(pipeline_id: int, request: Request, db: DbSession, user: CurrentUser):
    try:
        pipeline = pipeline_service.get_pipeline(db, pipeline_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    filter_user = None if user.has_perm(SystemPermission.RUN_VIEW_ALL) else user.id
    runs = run_service.list_runs(db, user_id=filter_user, pipeline_id=pipeline.id, limit=20)

    return templates.TemplateResponse(
        request,
        "pipelines/run.html",
        {
            "user": user,
            "pipeline": pipeline,
            "version": pipeline.active_version,
            "param_groups": run_service.get_step_manual_groups(pipeline),
            "file_steps": run_service.get_file_upload_steps(pipeline),
            "runs": runs,
            "queue_positions": run_service.get_queue_positions(db),
        },
    )


@router.post("/{pipeline_id}/run", dependencies=[RunPipelines])
async def start_pipeline_run(pipeline_id: int, request: Request, db: DbSession, user: CurrentUser):
    try:
        pipeline = pipeline_service.get_pipeline(db, pipeline_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    form_data = await request.form()
    raw_params: dict[str, str] = {}
    for group in run_service.get_step_manual_groups(pipeline):
        for fld in group["fields"]:
            fkey = fld["field_key"]
            val = form_data.get(f"param_{fkey}")
            raw_params[fkey] = str(val) if val is not None else ""

    uploaded_files: dict[int, tuple[str, bytes]] = {}
    for fstep in run_service.get_file_upload_steps(pipeline):
        step_order = fstep["step_order"]
        upload = form_data.get(f"file_step_{step_order}")
        if upload and getattr(upload, "filename", None):
            uploaded_files[step_order] = (upload.filename, await upload.read())

    try:
        run_service.create_run(db, pipeline, user, raw_params, uploaded_files)
    except run_service.RunServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(url=f"/pipelines/{pipeline.id}/run", status_code=303)


@router.get("/{pipeline_id}/runs-table", response_class=HTMLResponse, dependencies=[ViewPipelines])
def pipeline_runs_partial(pipeline_id: int, request: Request, db: DbSession, user: CurrentUser):
    try:
        pipeline = pipeline_service.get_pipeline(db, pipeline_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    filter_user = None if user.has_perm(SystemPermission.RUN_VIEW_ALL) else user.id
    runs = run_service.list_runs(db, user_id=filter_user, pipeline_id=pipeline.id, limit=20)

    return templates.TemplateResponse(
        request,
        "pipelines/_pipeline_runs_table.html",
        {
            "user": user,
            "pipeline": pipeline,
            "runs": runs,
            "queue_positions": run_service.get_queue_positions(db),
        },
    )


@router.post("/runs/{run_id}/cancel")
def cancel_pipeline_run(run_id: int, request: Request, db: DbSession, user: CurrentUser):
    try:
        run_service.cancel_run(db, run_id, user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except run_service.RunServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    referer = request.headers.get("referer") or "/pipelines/runs/my"
    return RedirectResponse(url=referer, status_code=303)


@router.get("/runs/{run_id}/download")
def download_run_result(run_id: int, db: DbSession, user: CurrentUser):
    try:
        abs_path = run_service.get_run_result_file(db, run_id, user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    return FileResponse(path=abs_path, filename=abs_path.name)