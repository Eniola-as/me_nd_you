from django.urls import path

from . import views

urlpatterns = [
    path("", views.landing_page, name="landing"),
    path("service-worker.js", views.service_worker, name="service_worker"),
    path("favicon.ico", views.favicon, name="favicon"),
    path("offline/", views.offline_page, name="offline"),
    # From before spaces had addresses: on to the same page of a space.
    path("modes/", views.old_space_page("modes/"), name="old_modes"),
    path("play/", views.old_space_page("play/"), name="old_play"),
    path("answers/", views.old_space_page("answers/"), name="old_answers"),
]

# Under /s/<space_id>/ and /api/s/<space_id>/ (me_nd_you/urls.py).
space_urlpatterns = [
    path("modes/", views.mode_select_page, name="modes"),
    path("play/", views.play_page, name="play"),
    path("answers/", views.answers_page, name="answers"),
    path("daily/", views.daily_page, name="daily"),
    path("topics/", views.topics_page, name="topics"),
    path("moments/", views.moments_page, name="moments"),
    path("moments/<int:note_id>/photo/", views.moment_photo, name="moment_photo"),
]
space_api_urlpatterns = [
    path("daily/", views.space_daily, name="space_daily"),
    path("daily/answer/", views.space_daily_action, {"action": "answer"}, name="space_daily_answer"),
    path("daily/swap/", views.space_daily_action, {"action": "swap"}, name="space_daily_swap"),
    path("daily/react/", views.space_daily_action, {"action": "react"}, name="space_daily_react"),
    path("mode/", views.space_mode, name="space_mode"),
    path("custom-questions/", views.add_space_custom_question, name="space_custom_questions"),
]
