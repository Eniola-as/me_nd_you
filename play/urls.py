from django.urls import path, register_converter

from . import link_views


class LinkToken:
    """A shared link's own part of its address (play.links.token)."""

    regex = r"[A-Za-z0-9_-]{4,120}\.[A-Za-z0-9]{6,12}"

    def to_python(self, value):
        return value

    to_url = to_python


register_converter(LinkToken, "link")

urlpatterns = [
    path("q/<link:given>/", link_views.shared_page, name="shared"),
    path("q/<link:given>/card.png", link_views.shared_picture, name="shared_picture"),
    path("q/<link:given>/guess/", link_views.shared_guess, name="shared_guess"),
    path("q/<link:given>/down/", link_views.take_down, name="shared_down"),
    path("turn/<slug:mode>/<uuid:space_id>/", link_views.your_turn, name="your_turn"),
]
space_api_urlpatterns = [path("share/", link_views.make_link, name="share_link")]
