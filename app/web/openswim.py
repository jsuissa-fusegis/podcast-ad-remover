"""Fork (roadmap P2): OpenSwim export page and actions."""
import asyncio
import logging

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from app.core import openswim_export
from app.core.config import settings
from app.web.auth import require_admin, require_auth
from app.web.permissions import require_episode_management

router = APIRouter()
logger = logging.getLogger(__name__)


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
        # Creating the dedicated folder is harmless; a missing folder on a fresh install is not an error.
        return {"ok": True, "path": str(openswim_export.check_export_dir(create=True)), "error": None}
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
        "export_config": await asyncio.to_thread(openswim_export.export_settings),
        "loudness_modes": openswim_export.LOUDNESS_MODES, "audio_formats": openswim_export.AUDIO_FORMATS,
    })


@router.post("/api/openswim/sync")
async def openswim_sync(user=Depends(require_admin)):
    result = await asyncio.to_thread(openswim_export.sync)
    if result.get("skipped"):
        raise HTTPException(409, f"Export skipped: {result['skipped']}")
    return {"status": "ok", **result}


@router.post("/api/openswim/settings")
async def openswim_settings(values: dict = Body(...), user=Depends(require_admin)):
    """Save export settings (part length, loudness, audio format). Applies to new exports."""
    try:
        saved = await asyncio.to_thread(openswim_export.save_export_settings, values)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"status": "ok", "settings": saved}


@router.post("/api/openswim/reexport")
async def openswim_reexport(user=Depends(require_admin)):
    """Rebuild all exports at their current numbers (for example after changing EXPORT_MAX_PART_MINUTES)."""
    count = await asyncio.to_thread(openswim_export.reexport_all)
    result = await asyncio.to_thread(openswim_export.sync)
    return {"status": "ok", "requeued": count, **result}


@router.post("/api/openswim/retry")
async def openswim_retry(user=Depends(require_admin)):
    count = await asyncio.to_thread(openswim_export.retry_failed)
    result = await asyncio.to_thread(openswim_export.sync)
    return {"status": "ok", "retried": count, **result}


@router.post("/api/openswim/clear")
async def openswim_clear(episode_ids: list[int] | None = Body(default=None, embed=True),
                         delete_source: bool = Body(default=False, embed=True),
                         renumber: bool = Body(default=False, embed=True), user=Depends(require_admin)):
    """Remove exported copies; with ``delete_source`` also delete the app's ad-free audio.

    Source deletion uses the processor's normal episode deletion (the same as "Ignore episode and
    remove files"): the episode is marked ignored and its files are removed. Processing history, and
    therefore the episode picker's resume point, is kept, so the episode can be downloaded again later.
    """
    try:
        cleared = await asyncio.to_thread(openswim_export.clear, episode_ids)
    except openswim_export.ExportUnavailable as exc:
        raise HTTPException(409, str(exc)) from None
    deleted = 0
    if delete_source and cleared:
        from app.core.processor import Processor
        processor = Processor()
        for episode_id in cleared:
            if await processor.delete_episode(episode_id):
                deleted += 1
    renumbered = 0
    if renumber and cleared:
        # Close the gaps the removals left: the remaining files become 001, 002, ... in the same order.
        try:
            renumbered = (await asyncio.to_thread(openswim_export.reorder, None))["renamed"]
        except (ValueError, openswim_export.ExportUnavailable) as exc:
            logger.warning("OpenSwim renumber after removal skipped: %s", exc)
    return {"status": "ok", "cleared": len(cleared), "deleted": deleted, "renumbered": renumbered}


@router.post("/api/openswim/order")
async def openswim_order(episode_ids: list[int] = Body(..., embed=True), user=Depends(require_admin)):
    """Renumber the export folder to the given order (fork roadmap P3)."""
    try:
        result = await asyncio.to_thread(openswim_export.reorder, episode_ids)
    except openswim_export.ExportUnavailable as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"status": "ok", **result}


@router.post("/api/openswim/episodes/{episode_id}")
async def openswim_add_episode(episode_id: int, user=Depends(require_auth)):
    require_episode_management(user, episode_id)
    try:
        await asyncio.to_thread(openswim_export.queue_episode, episode_id)
    except LookupError as exc:
        raise HTTPException(422, str(exc)) from None
    result = await asyncio.to_thread(openswim_export.sync)
    return {"status": "ok", **result}


@router.post("/api/openswim/uploads")
async def openswim_upload(files: list[UploadFile] = File(...), kind: str = Form(...), name: str = Form(""),
                          user=Depends(require_admin)):
    """Add your own audio files: ``podcast`` = remove ads first, ``clean`` = straight to the folder."""
    from app.core import uploads
    if kind not in uploads.UPLOAD_KINDS:
        raise HTTPException(422, "Choose whether the files need ads removed or are already clean")
    staged, errors = [], []
    try:
        for upload in files:
            path = None
            try:
                path = await asyncio.to_thread(uploads.save_stream, upload.file.read, upload.filename or "")
                meta = await asyncio.to_thread(uploads.read_metadata, path, upload.filename or path.name)
                meta["_path"] = path
                staged.append(meta)
            except uploads.UploadError as exc:
                errors.append(str(exc))
                if path is not None:
                    path.unlink(missing_ok=True)
            finally:
                await upload.close()
        if not staged:
            raise HTTPException(422, "; ".join(errors) or "No files received")
        ordered = uploads.sort_uploads(staged)
        show = name.strip() or ordered[0]["album"] or ordered[0]["artist"] or ""
        owner = getattr(user, "id", None)
        subscription_id = await asyncio.to_thread(
            uploads.upload_subscription, kind, show, owner if owner and owner > 0 else None)
        created = []
        for index, meta in enumerate(ordered):
            try:
                episode_id = await asyncio.to_thread(
                    uploads.add_upload, meta["_path"], meta, kind=kind, subscription_id=subscription_id,
                    order_index=index)
                created.append({"episode_id": episode_id, "title": meta["title"]})
            except uploads.UploadError as exc:
                errors.append(str(exc))
    finally:
        for meta in staged:
            meta["_path"].unlink(missing_ok=True)  # already moved when stored; removes leftovers only
    return {"status": "ok", "kind": kind, "subscription_id": subscription_id, "created": created, "errors": errors}
