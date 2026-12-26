from django.urls import path

from . import views

urlpatterns = [
    path("start/", views.start_page, name="start"),
    path("space/", views.space, name="space"),
    path("spaces/", views.spaces_hub, name="spaces"),
    path("invite/", views.invitation_page, name="invitation_page"),
    path("invite/welcome/", views.invitation_welcome, name="invitation_welcome"),
    path("invite/guess/", views.invitation_guess, name="invitation_guess"),
]

# Under /api/s/<space_id>/ (me_nd_you/urls.py).
space_api_urlpatterns = [
    path("here/", views.here_yet, name="space_here"),
]

# Under /s/<space_id>/ (me_nd_you/urls.py).
space_urlpatterns = [
    path("", views.space_page, name="space_page"),
    path("us/", views.us_page, name="space_us"),
    path("welcome/", views.welcome_page, name="space_welcome"),
    path("three/", views.three_page, name="space_three"),
]
