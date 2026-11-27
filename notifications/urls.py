from django.urls import path

from . import views

urlpatterns = [
    path("notifications/<int:notification_id>/open/", views.open_notification, name="open_notification"),
    path("api/push/key/", views.push_key, name="push_key"),
    path("api/push/subscribe/", views.push_subscribe, name="push_subscribe"),
    path("api/push/unsubscribe/", views.push_unsubscribe, name="push_unsubscribe"),
]

# Under /s/<space_id>/ and /api/s/<space_id>/ (me_nd_you/urls.py).
space_urlpatterns = [
    path("notifications/read-all/", views.read_all, name="notifications_read_all"),
]
space_api_urlpatterns = [
    path("notifications/", views.notification_list, name="notification_list"),
]
