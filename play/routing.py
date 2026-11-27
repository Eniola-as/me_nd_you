from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    # The space is in the address; the consumer checks membership of it.
    re_path(r"ws/s/(?P<space_id>[^/]{1,64})/room/(?P<game>[a-z_]{1,30})/(?P<variant>[a-z_]{1,20})/$",
            consumers.RoomConsumer.as_asgi()),
]
