import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_GET, require_POST

from couples.access import space_member_required, space_url

from . import push
from . import services
from .models import PushSubscription

MAX_DEVICES = 10  # Per person; the oldest goes first.


def _signed_in_json(view):
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"detail": "Sign in first."}, status=403)
        return view(request, *args, **kwargs)

    return wrapped


@require_GET
@_signed_in_json
def notification_list(request, space_id):
    """This person's notifications in this space (never anyone else's,
    and never any message or answer text). Not a member: 404."""
    from couples.access import space_for

    couple = space_for(request.user, space_id).couple
    items = [{"id": n["id"], "text": n["text"], "url": n["url"], "unread": n["unread"], "at": n["at"].isoformat()}
             for n in services.recent(request.user, couple)]
    return JsonResponse({"unread": services.unread_count(request.user, couple), "items": items})


@login_required
@require_POST
def open_notification(request, notification_id):
    """Open one of your notifications, in a space you're still in."""
    note = services.current(request.user).filter(pk=notification_id).first()
    if note is None:
        raise Http404()
    services.mark_read(request.user, ids=[note.pk])
    return redirect(services.url_for(note.kind, note.mode, note.couple_id))


@space_member_required
@require_POST
def read_all(request):
    """Mark all your notifications in this space read."""
    services.mark_read(request.user, couple_id=request.space.pk)
    return redirect(space_url(request.space, "#notifications"))


def _json_body(request):
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


@require_POST
@_signed_in_json
def push_subscribe(request):
    """Store this device's push subscription for the signed-in person. A
    device someone else turned on before moves to this person."""
    body = _json_body(request)
    endpoint, keys = body.get("endpoint"), body.get("keys")
    valid = (push.valid_endpoint(endpoint)
             and isinstance(keys, dict) and all(isinstance(keys.get(k), str) and 0 < len(keys[k]) <= 200
                                                for k in ("p256dh", "auth")))
    if not valid:
        return JsonResponse({"detail": "That isn't a push subscription."}, status=400)
    with transaction.atomic():
        PushSubscription.objects.update_or_create(
            endpoint=endpoint, defaults={"user": request.user, "p256dh": keys["p256dh"], "auth": keys["auth"]},
        )
        extra = PushSubscription.objects.filter(user=request.user).order_by("-created_at")[MAX_DEVICES:]
        PushSubscription.objects.filter(pk__in=list(extra.values_list("pk", flat=True))).delete()
    return JsonResponse({"ok": True}, status=201)


@require_POST
@_signed_in_json
def push_unsubscribe(request):
    endpoint = _json_body(request).get("endpoint")
    if isinstance(endpoint, str):
        PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    return HttpResponse(status=204)


@require_GET
def push_key(request):
    """The public VAPID key browsers need to subscribe (empty: push is off)."""
    return JsonResponse({"key": settings.VAPID_PUBLIC_KEY or ""})
