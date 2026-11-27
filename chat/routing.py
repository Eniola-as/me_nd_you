from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    # The space is in the address; the consumer checks membership of it.
    re_path(r"ws/s/(?P<space_id>[^/]{1,64})/chat/$", consumers.ChatConsumer.as_asgi()),
]
