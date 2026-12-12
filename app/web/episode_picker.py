"""Fork (roadmap P1): set or clear a podcast's manual "start the list here" episode marker."""
from fastapi import APIRouter, Depends, HTTPException

from app.core import episode_picker
from app.core.permissions import can_manage_subscription
from app.infra.repository import SubscriptionRepository
from app.web.auth import require_auth

router = APIRouter()


def _payload(resume):
    from app.web.router import templates  # imported lazily: router is the larger module
    return {"status": "ok", "resume": resume,
            "resume_html": templates.get_template("_resume_point.html").render(resume=resume)}


def _managed_subscription(subscription_id: int, user):
    sub = SubscriptionRepository().get_by_id(subscription_id)
    if sub is None:
        raise HTTPException(404, "Subscription not found")
    if not can_manage_subscription(user, sub):
        raise HTTPException(403, "Only admins and the podcast owner can change where the list starts")
    return sub


@router.post("/api/subscriptions/{subscription_id}/resume-point")
async def set_resume_point(subscription_id: int, episode_id: int, user=Depends(require_auth)):
    _managed_subscription(subscription_id, user)
    try:
        resume = episode_picker.set_start_episode(subscription_id, episode_id)
    except LookupError as exc:
        raise HTTPException(422, str(exc)) from None
    return _payload(resume)


@router.delete("/api/subscriptions/{subscription_id}/resume-point")
async def clear_resume_point(subscription_id: int, user=Depends(require_auth)):
    _managed_subscription(subscription_id, user)
    return _payload(episode_picker.clear_start_episode(subscription_id))
