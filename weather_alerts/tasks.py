"""
Celery Tasks for Weather Alert System

Task Priority Queues:
- 'critical': Extreme weather, dispatch immediately
- 'default': Regular polling
- 'low': Cleanup, reporting
"""
import logging
from datetime import timedelta
from celery import shared_task
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(queue='critical', max_retries=3, default_retry_delay=30)
def dispatch_critical_alert(alert_id: int):
    """Dispatch a critical alert immediately with retry support."""
    from weather_alerts.models import TruckWeatherAlert
    from notifications.services import NotificationDispatcher

    try:
        alert = TruckWeatherAlert.objects.select_related(
            'truck', 'truck__current_operator', 'weather_event'
        ).get(id=alert_id)
    except TruckWeatherAlert.DoesNotExist:
        logger.error(f"Alert {alert_id} not found")
        return

    dispatcher = NotificationDispatcher()
    success = dispatcher.dispatch(alert)

    if success:
        alert.status = 'sent'
        alert.sent_at = timezone.now()
        alert.save(update_fields=['status', 'sent_at'])
        logger.info(f"Critical alert {alert_id} dispatched for truck {alert.truck.truck_id}")
    else:
        raise dispatch_critical_alert.retry(countdown=30)


@shared_task(queue='default')
def poll_weather_for_all_active_trucks():
    """
    Periodic task: runs every 5 minutes via Celery Beat.
    Polls weather for all trucks on road, generates and dispatches alerts.
    """
    from fleet_management.models import Truck
    from weather_alerts.services import WeatherAlertService

    active_trucks = Truck.objects.filter(status='active').select_related(
        'current_operator', 'truck_type'
    )

    logger.info(f"Polling weather for {active_trucks.count()} active trucks")
    service = WeatherAlertService()
    alerts_created = 0

    for truck in active_trucks:
        try:
            alert = service.process_truck(truck)
            if alert:
                alerts_created += 1
                if alert.is_critical:
                    dispatch_critical_alert.apply_async(args=[alert.id], queue='critical')
                else:
                    dispatch_non_critical_alert.apply_async(args=[alert.id], queue='default')
        except Exception as e:
            logger.error(f"Error processing truck {truck.truck_id}: {e}", exc_info=True)

    return {'trucks_processed': active_trucks.count(), 'alerts_created': alerts_created}


@shared_task(queue='critical')
def check_severe_weather_alerts():
    """
    High-frequency check (every 1 minute) for government-issued severe alerts.
    Handles tornadoes, hurricanes, and similar life-threatening events faster.
    """
    from fleet_management.models import Truck
    from weather_alerts.services import fetch_weather_for_location
    from weather_alerts.models import TruckWeatherAlert, WeatherEvent
    from notifications.services import NotificationDispatcher

    active_trucks = Truck.objects.filter(status='active').select_related('current_operator', 'truck_type')
    EXTREME_KEYWORDS = ['tornado', 'hurricane', 'typhoon', 'extreme', 'blizzard', 'flash flood', 'high wind']
    dispatcher = NotificationDispatcher()
    alerts_triggered = 0

    for truck in active_trucks:
        if not truck.has_valid_location:
            continue
        lat, lng = float(truck.current_latitude), float(truck.current_longitude)
        weather_result = fetch_weather_for_location(lat, lng)
        provider_alerts = weather_result.get('alerts', [])

        for provider_alert in provider_alerts:
            event_name = provider_alert.get('event', '').lower()
            if not any(kw in event_name for kw in EXTREME_KEYWORDS):
                continue
            # Dedup check: avoid sending same alert again within 2 hours
            existing = TruckWeatherAlert.objects.filter(
                truck=truck,
                weather_event__title__icontains=provider_alert.get('event', ''),
                status__in=['sent', 'acknowledged'],
                created_at__gte=timezone.now() - timedelta(hours=2)
            ).exists()
            if existing:
                continue

            sev = 5 if any(w in event_name for w in ['tornado', 'hurricane']) else 4
            event = WeatherEvent.objects.create(
                event_type=_map_nws_event(event_name), severity=sev,
                title=provider_alert.get('event', 'Severe Weather'),
                description=provider_alert.get('description', ''),
                center_latitude=truck.current_latitude, center_longitude=truck.current_longitude,
                affected_radius_km=100, event_start=timezone.now(), is_active=True, source='nws',
            )
            alert = TruckWeatherAlert.objects.create(
                truck=truck, operator=truck.current_operator, weather_event=event,
                severity=sev, is_critical=True,
                alert_message=(
                    f"EXTREME WEATHER: {provider_alert.get('event')}\n"
                    f"Truck {truck.truck_id} - IMMEDIATE ACTION REQUIRED.\n"
                    f"{provider_alert.get('description', '')[:300]}"
                ),
                recommended_action="STOP IMMEDIATELY. Contact dispatch. Follow emergency procedures.",
                alternate_route_suggested=True,
                truck_latitude_at_alert=truck.current_latitude,
                truck_longitude_at_alert=truck.current_longitude, distance_to_event_km=0,
            )
            dispatcher.dispatch(alert)
            alert.status = 'sent'
            alert.sent_at = timezone.now()
            alert.save(update_fields=['status', 'sent_at'])
            alerts_triggered += 1

    return {'extreme_alerts_triggered': alerts_triggered}


@shared_task(queue='default')
def dispatch_non_critical_alert(alert_id: int):
    """Dispatch an advisory or warning-level alert via normal channel."""
    from weather_alerts.models import TruckWeatherAlert
    from notifications.services import NotificationDispatcher
    try:
        alert = TruckWeatherAlert.objects.select_related('truck', 'truck__current_operator').get(id=alert_id)
    except TruckWeatherAlert.DoesNotExist:
        return
    dispatcher = NotificationDispatcher()
    if dispatcher.dispatch(alert):
        alert.status = 'sent'
        alert.sent_at = timezone.now()
        alert.save(update_fields=['status', 'sent_at'])


@shared_task(queue='low')
def cleanup_old_alerts():
    """Daily cleanup: resolve stale alerts, purge expired weather cache."""
    from weather_alerts.models import TruckWeatherAlert, WeatherEvent, WeatherCache
    cutoff = timezone.now() - timedelta(days=7)
    old = TruckWeatherAlert.objects.filter(created_at__lt=cutoff, status__in=['pending', 'sent'])
    count = old.count()
    old.update(status='resolved', resolved_at=timezone.now())
    WeatherEvent.objects.filter(event_start__lt=cutoff, is_active=True).update(is_active=False)
    expired = WeatherCache.objects.filter(expires_at__lt=timezone.now() - timedelta(hours=1))
    cache_count = expired.count()
    expired.delete()
    return {'alerts_resolved': count, 'cache_entries_purged': cache_count}


@shared_task(queue='default')
def update_truck_location(truck_id: int, latitude: float, longitude: float,
                           speed_kmh: float = None, heading: float = None):
    """Update truck GPS location and log to history. Called from GPS ingest endpoint."""
    from fleet_management.models import Truck, TruckLocationHistory
    try:
        truck = Truck.objects.get(id=truck_id)
    except Truck.DoesNotExist:
        logger.error(f"Truck ID {truck_id} not found for location update")
        return
    truck.current_latitude = latitude
    truck.current_longitude = longitude
    truck.last_location_update = timezone.now()
    truck.save(update_fields=['current_latitude', 'current_longitude', 'last_location_update'])
    TruckLocationHistory.objects.create(
        truck=truck, latitude=latitude, longitude=longitude,
        speed_kmh=speed_kmh, heading_degrees=heading, recorded_at=timezone.now()
    )


def _map_nws_event(event_name: str) -> str:
    if 'tornado' in event_name:
        return 'tornado'
    if 'hurricane' in event_name or 'typhoon' in event_name:
        return 'hurricane'
    if 'blizzard' in event_name:
        return 'blizzard'
    if 'flood' in event_name:
        return 'flash_flood'
    if 'wind' in event_name:
        return 'high_wind'
    if 'ice' in event_name:
        return 'ice_storm'
    return 'advisory'
