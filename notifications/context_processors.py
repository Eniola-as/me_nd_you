def unread(request):
    """The unread count for member pages' "N new notifications" link: on a
    space's pages, that space's; elsewhere, all the person's spaces'."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from .services import unread_count

    return {"notification_unread": unread_count(user, getattr(request, "space", None))}
