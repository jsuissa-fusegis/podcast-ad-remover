"""Fork (roadmap P2): OpenSwim export page and actions."""
import asyncio

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.core import openswim_export
from app.core.config import settings
from app.web.auth import require_admin, require_auth
from app.web.permissions import require_episode_management

router = APIRouter()


def _summary(items):
    ready = [i for i in items if i["status"] == "exported"]
    return {
        "count": len(ready),
        "bytes": sum(i["bytes"] or 0 for i in ready),
        "seconds": sum(i["duration"] or 0 for i in ready),
        "pending": sum(1 for i in items if i["status"] == "pending"),
        "failed": sum(1 for i in items if i["status"] == "failed"),
        "missing": sum(1 for i in ready if not i["present"]),
    }


def _folder_status():
    try:
        return {"ok": True, "path": str(openswim_export.check_export_dir(create=False)), "error": None}
    except openswim_export.ExportUnavailable as exc:
        return {"ok": False, "path": str(openswim_export.export_dir()), "error": str(exc)}


@router.get("/openswim", response_class=HTMLResponse)
async def openswim_page(request: Request, user=Depends(require_admin)):
    from app.web.router import format_duration, get_csp_nonce, templates
    items = await asyncio.to_thread(openswim_export.list_exports)
    return templates.TemplateResponse(request=request, name="openswim.html", context={
        "request": request, "user": user, "csp_nonce": get_csp_nonce(request),
        "items": items, "summary": _summary(items), "folder": _folder_status(),
        "host_dir": settings.EXPORT_HOST_DIR or "./data/openswim_ready",
        "enabled": openswim_export.enabled(), "format_duration": format_duration,
    })


@router.post("/api/openswim/sync")
async def openswim_sync(user=Depends(require_admin)):
    result = await asyncio.to_thread(openswim_export.sync)
    if result.get("skipped"):
        raise HTTPException(409, f"Export skipped: {result['skipped']}")
    return {"status": "ok", **result}


@router.post("/api/openswim/retry")
async def openswim_retry(user=Depends(require_admin)):
    count = await asyncio.to_thread(openswim_export.retry_failed)
    result = await asyncio.to_thread(openswim_export.sync)
    return {"status": "ok", "retried": count, **result}


@router.post("/api/openswim/clear")
async def openswim_clear(episode_ids: list[int] | None = Body(default=None, embed=True), user=Depends(require_admin)):
    try:
        cleared = await asyncio.to_thread(openswim_export.clear, episode_ids)
    except openswim_export.ExportUnavailable as exc:
        raise HTTPException(409, str(exc)) from None
    return {"status": "ok", "cleared": cleared}


@router.post("/api/openswim/episodes/{episode_id}")
async def openswim_add_episode(episode_id: int, user=Depends(require_auth)):
    require_episode_management(user, episode_id)
    try:
        await asyncio.to_thread(openswim_export.queue_episode, episode_id)
    except LookupError as exc:
        raise HTTPException(422, str(exc)) from None
    result = await asyncio.to_thread(openswim_export.sync)
    return {"status": "ok", **result}
