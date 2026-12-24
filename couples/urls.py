from django.urls import path

from . import views

urlpatterns = [
    path("space/", views.space, name="space"),
    path("spaces/", views.spaces_hub, name="spaces"),
    path("invite/", views.invitation_page, name="invitation_page"),
    path("invite/welcome/", views.invitation_welcome, name="invitation_welcome"),
]

# Under /s/<space_id>/ (me_nd_you/urls.py).
space_urlpatterns = [
    path("", views.space_page, name="space_page"),
]
