def space(request):
    """On a space's pages, the addresses its links, forms, APIs and sockets
    use, all naming that space."""
    current = getattr(request, "space", None)
    if current is None:
        return {}
    return {"space": current, "space_url": f"/s/{current.pk}/", "space_api": f"/api/s/{current.pk}/",
            "space_ws": f"/ws/s/{current.pk}/",
            # "partner" in a couple space, "friend" in a friends space.
            "mate": current.other_word, "space_noun": current.noun}
