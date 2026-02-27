"""
weather_alerts/consumers.py

WebSocket consumer for real-time alert delivery.

Operators connect to:  ws://.../ws/fleet/          → receives all fleet alerts
Drivers connect to:    ws://.../ws/driver/<id>/    → receives only their alerts

The consumer uses Django Channels group messaging.
Celery tasks push into these groups when alerts fire.
"""

import json
import logging

from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async

logger = logging.getLogger("weather_alerts")


class FleetAlertConsumer(AsyncWebsocketConsumer):
    """
    Operator-facing WebSocket.
    Receives all alerts for the operator's fleet in real time.
    """

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            await self.close()
            return

        operator = await self._get_operator(user)
        if not operator:
            await self.close()
            return

        self.operator_id = str(operator.id)
        self.group_name = f"operator_{self.operator_id}"

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        logger.info("FleetAlertConsumer: operator %s connected", self.operator_id)

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        """Operators can send ping/keep-alive messages."""
        try:
            data = json.loads(text_data)
            if data.get("type") == "ping":
                await self.send(text_data=json.dumps({"type": "pong"}))
        except json.JSONDecodeError:
            pass

    # ---- Event handlers (called by channel layer group_send) ----

    async def alert_new(self, event):
        """Push a new alert to connected operator dashboards."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "alert.new",
                    "alert_id": event["alert_id"],
                    "severity": event["severity"],
                    "truck_registration": event.get("truck_registration"),
                    "event_type": event.get("event_type"),
                    "message": event.get("message"),
                    "suggested_action": event.get("suggested_action"),
                    "created_at": event.get("created_at"),
                }
            )
        )

    async def alert_acknowledged(self, event):
        """Notify operator dashboard that a driver acknowledged an alert."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "alert.acknowledged",
                    "alert_id": event["alert_id"],
                    "truck_id": event["truck_id"],
                    "driver_name": event.get("driver_name"),
                }
            )
        )

    @database_sync_to_async
    def _get_operator(self, user):
        from weather_alerts.models import Operator

        try:
            return user.operator
        except Operator.DoesNotExist:
            return None


class DriverAlertConsumer(AsyncWebsocketConsumer):
    """
    Driver-facing WebSocket.
    Receives personal alerts in real time.
    The driver's mobile app connects here for low-latency alert delivery
    as a complement to FCM push (FCM can be delayed by the OS).
    """

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            await self.close()
            return

        driver = await self._get_driver(user)
        if not driver:
            await self.close()
            return

        self.driver_id = str(driver.id)
        self.group_name = f"driver_{self.driver_id}"

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        logger.info("DriverAlertConsumer: driver %s connected", self.driver_id)

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        try:
            data = json.loads(text_data)
            if data.get("type") == "ping":
                await self.send(text_data=json.dumps({"type": "pong"}))
        except json.JSONDecodeError:
            pass

    async def alert_new(self, event):
        """Deliver alert directly to the driver's app over WebSocket."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "alert.new",
                    "alert_id": event["alert_id"],
                    "severity": event["severity"],
                    "event_type": event.get("event_type"),
                    "message": event.get("message"),
                    "suggested_action": event.get("suggested_action"),
                    "requires_acknowledgement": True,
                }
            )
        )

    @database_sync_to_async
    def _get_driver(self, user):
        from weather_alerts.models import Driver

        try:
            return user.driver
        except Driver.DoesNotExist:
            return None
