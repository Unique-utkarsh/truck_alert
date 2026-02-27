from django.urls import re_path
from .consumers import FleetAlertConsumer, DriverAlertConsumer

websocket_urlpatterns = [
    re_path(r"ws/fleet/$", FleetAlertConsumer.as_asgi()),
    re_path(r"ws/driver/(?P<driver_id>[0-9a-f-]+)/$", DriverAlertConsumer.as_asgi()),
]
