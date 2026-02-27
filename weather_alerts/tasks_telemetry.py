"""
Additional task: process_telemetry_ping
Appended logic for the TelemetryIngestView background processing.
"""
# Append to weather_alerts/tasks.py – separate file to avoid circular import issues
# In production, merge this into tasks.py

from celery import shared_task
from datetime import datetime


@shared_task
def process_telemetry_ping(
    truck_id: str,
    latitude: float,
    longitude: float,
    speed_kmh: float = 0,
    heading: float = 0,
    recorded_at: str = None,
):
    """
    Async wrapper around LocationProcessor.process().
    Called from TelemetryIngestView so the HTTP response returns immediately.
    """
    from weather_alerts.services import LocationProcessor

    processor = LocationProcessor()
    dt = datetime.fromisoformat(recorded_at) if recorded_at else None
    processor.process(
        truck_id=truck_id,
        latitude=latitude,
        longitude=longitude,
        speed_kmh=speed_kmh,
        heading=heading,
        recorded_at=dt,
    )
