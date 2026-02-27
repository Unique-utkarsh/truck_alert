"""
weather_alerts/services/weather_engine.py

Core service layer:
  WeatherAPIClient   - Fetches data from the external weather API
  AlertRuleEngine    - Applies configurable rules to decide if an alert fires
  AlertDispatcher    - Creates Alert records and triggers notifications
  LocationProcessor  - Ingests GPS telemetry, triggers checks
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger("weather_alerts")


#-----------------------------------------------------

def haversine_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Returns the great-circle distance in km between two coordinates.
    Uses the Haversine formula.
    """
    R = 6371.0 
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))



@dataclass
class WeatherCondition:
    """Normalised weather data point fetched from the external API."""

    latitude: float
    longitude: float
    event_type: str
    severity: str
    title: str
    description: str
    wind_speed_kmh: Optional[float] = None
    visibility_m: Optional[float] = None
    precipitation_mm: Optional[float] = None
    temperature_c: Optional[float] = None
    radius_km: float = 50.0
    valid_from: Optional[datetime] = None
    valid_until: Optional[datetime] = None
    external_id: str = ""
    source: str = "OpenWeatherMap"


class WeatherAPIClient:
    """
    Thin adapter around the external weather API.

    In production, replace _fetch_alerts() with real HTTP calls.
    The design uses an adapter so it's trivially swappable (e.g. switch
    from OpenWeatherMap to Tomorrow.io without touching AlertRuleEngine).
    """

    def fetch_conditions_for_area(
        self, latitude: float, longitude: float, radius_km: float = 100
    ) -> list[WeatherCondition]:
        """
        Fetch current weather conditions around a lat/lon point.
        Returns a list of WeatherCondition objects.
        """
        import requests  
        try:
            
            url = f"{settings.WEATHER_API_BASE_URL}/onecall"
            params = {
                "lat": latitude,
                "lon": longitude,
                "appid": settings.WEATHER_API_KEY,
                "units": "metric",
                "exclude": "minutely,hourly,daily",
            }
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            logger.error("Weather API request failed: %s", exc)
            return []

        return self._parse_response(data, latitude, longitude)

    def _parse_response(
        self, data: dict, lat: float, lon: float
    ) -> list[WeatherCondition]:
        conditions: list[WeatherCondition] = []

     
        for alert in data.get("alerts", []):
            severity = self._classify_severity(alert.get("event", ""), alert)
            conditions.append(
                WeatherCondition(
                    latitude=lat,
                    longitude=lon,
                    event_type=self._map_event_type(alert.get("event", "")),
                    severity=severity,
                    title=alert.get("event", "Weather Alert"),
                    description=alert.get("description", ""),
                    valid_from=datetime.utcfromtimestamp(alert.get("start", 0)),
                    valid_until=datetime.utcfromtimestamp(alert.get("end", 0)),
                    external_id=str(alert.get("sender_name", "")),
                    source=alert.get("sender_name", "OpenWeatherMap"),
                    radius_km=50,
                )
            )

    
        if current:
            derived = self._derive_conditions_from_current(current, lat, lon)
            conditions.extend(derived)

        return conditions

    def _derive_conditions_from_current(
        self, current: dict, lat: float, lon: float
    ) -> list[WeatherCondition]:
        """
        Synthesize WeatherCondition objects from raw current-weather metrics.
        This fires even when the API has no explicit 'alert' block.
        """
        results = []
        wind_speed_ms = current.get("wind_speed", 0)
        wind_speed_kmh = wind_speed_ms * 3.6
        visibility_m = current.get("visibility", 10000)
        temp_c = current.get("temp", 20)
        rain_1h_mm = current.get("rain", {}).get("1h", 0)
        snow_1h_mm = current.get("snow", {}).get("1h", 0)

        if wind_speed_kmh >= settings.ALERT_WIND_SPEED_CRITICAL_KMH:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="HIGH_WIND",
                    severity="CRITICAL",
                    title=f"Dangerous winds: {wind_speed_kmh:.0f} km/h",
                    description=(
                        f"Wind speed of {wind_speed_kmh:.1f} km/h exceeds safe driving limits. "
                        "High-profile vehicles like trucks are at serious risk of overturning."
                    ),
                    wind_speed_kmh=wind_speed_kmh,
                    radius_km=30,
                )
            )
        elif wind_speed_kmh >= settings.ALERT_WIND_SPEED_WARNING_KMH:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="HIGH_WIND",
                    severity="WARNING",
                    title=f"Strong winds: {wind_speed_kmh:.0f} km/h",
                    description=(
                        f"Wind speed of {wind_speed_kmh:.1f} km/h. "
                        "Reduce speed and exercise caution on exposed roads."
                    ),
                    wind_speed_kmh=wind_speed_kmh,
                    radius_km=30,
                )
            )

        if visibility_m <= settings.ALERT_VISIBILITY_CRITICAL_M:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="FOG",
                    severity="CRITICAL",
                    title=f"Near-zero visibility: {visibility_m:.0f}m",
                    description=(
                        f"Visibility reduced to {visibility_m:.0f}m. "
                        "Stop at next safe location. Do not continue driving."
                    ),
                    visibility_m=visibility_m,
                    radius_km=20,
                )
            )
        elif visibility_m <= settings.ALERT_VISIBILITY_WARNING_M:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="FOG",
                    severity="WARNING",
                    title=f"Low visibility: {visibility_m:.0f}m",
                    description=(
                        f"Visibility is {visibility_m:.0f}m due to fog/mist. "
                        "Reduce speed and use fog lights."
                    ),
                    visibility_m=visibility_m,
                    radius_km=20,
                )
            )

        if rain_1h_mm >= settings.ALERT_PRECIPITATION_CRITICAL_MM:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="HEAVY_RAIN",
                    severity="CRITICAL",
                    title=f"Extreme rainfall: {rain_1h_mm:.0f}mm/h",
                    description=(
                        f"Rainfall of {rain_1h_mm:.1f}mm/h. Flooding possible. "
                        "Avoid low-lying roads."
                    ),
                    precipitation_mm=rain_1h_mm,
                    radius_km=40,
                )
            )
        elif rain_1h_mm >= settings.ALERT_PRECIPITATION_WARNING_MM:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="HEAVY_RAIN",
                    severity="WARNING",
                    title=f"Heavy rain: {rain_1h_mm:.0f}mm/h",
                    description=(
                        f"Rainfall of {rain_1h_mm:.1f}mm/h. Reduce speed on wet roads."
                    ),
                    precipitation_mm=rain_1h_mm,
                    radius_km=40,
                )
            )

        if snow_1h_mm > 0:
            severity = "CRITICAL" if snow_1h_mm > 10 else "WARNING"
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="SNOW",
                    severity=severity,
                    title=f"Snowfall: {snow_1h_mm:.1f}mm/h",
                    description=(
                        f"Snowfall of {snow_1h_mm:.1f}mm/h. "
                        "Use chains if required. Road surfaces may be icy."
                    ),
                    precipitation_mm=snow_1h_mm,
                    temperature_c=temp_c,
                    radius_km=40,
                )
            )

        if temp_c <= settings.ALERT_TEMPERATURE_CRITICAL_LOW_C:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="ICE",
                    severity="CRITICAL",
                    title=f"Extreme cold: {temp_c:.1f}°C – Black ice likely",
                    description=(
                        f"Temperature is {temp_c:.1f}°C. Black ice is likely on bridges, "
                        "overpasses and shaded sections. Reduce speed significantly."
                    ),
                    temperature_c=temp_c,
                    radius_km=50,
                )
            )
        elif temp_c >= settings.ALERT_TEMPERATURE_CRITICAL_HIGH_C:
            results.append(
                WeatherCondition(
                    latitude=lat, longitude=lon,
                    event_type="EXTREME_HEAT",
                    severity="WARNING",
                    title=f"Extreme heat: {temp_c:.1f}°C",
                    description=(
                        f"Temperature is {temp_c:.1f}°C. Risk of tyre blowouts. "
                        "Check tyre pressures. Ensure driver hydration."
                    ),
                    temperature_c=temp_c,
                    radius_km=50,
                )
            )

        return results

    def _classify_severity(self, event_name: str, alert_data: dict) -> str:
        name_lower = event_name.lower()
        if any(w in name_lower for w in ["tornado", "hurricane", "extreme", "emergency"]):
            return "CRITICAL"
        if any(w in name_lower for w in ["warning", "flood", "storm", "blizzard"]):
            return "WARNING"
        return "INFO"

    def _map_event_type(self, event_name: str) -> str:
        mapping = {
            "tornado": "TORNADO",
            "hurricane": "STORM",
            "tropical storm": "STORM",
            "thunderstorm": "STORM",
            "flood": "FLOOD",
            "flash flood": "FLOOD",
            "blizzard": "SNOW",
            "ice storm": "ICE",
            "winter storm": "SNOW",
            "fog": "FOG",
            "wind": "HIGH_WIND",
            "dust": "DUST_STORM",
            "heat": "EXTREME_HEAT",
            "cold": "EXTREME_COLD",
            "hail": "HAIL",
        }
        lower = event_name.lower()
        for key, value in mapping.items():
            if key in lower:
                return value
        return "STORM"


@dataclass
class AlertRule:
    """
    A single rule that determines whether a WeatherCondition should
    generate an Alert for a given truck/distance combination.

    Fields
    ------
    name:             Human-readable rule name (used in logs).
    event_types:      Set of WeatherEvent.EventType values this rule matches.
                      Empty set = match all types.
    min_severity:     Minimum severity needed to trigger. INFO < WARNING < CRITICAL.
    max_distance_km:  Truck must be within this distance of the event centre.
    suggested_action: Template text for the suggested action field on Alert.
    """

    name: str
    event_types: set = field(default_factory=set)
    min_severity: str = "WARNING"
    max_distance_km: float = 100.0
    suggested_action: str = ""

    SEVERITY_ORDER = {"INFO": 0, "WARNING": 1, "CRITICAL": 2}

    def matches(self, condition: WeatherCondition, distance_km: float) -> bool:
        if self.event_types and condition.event_type not in self.event_types:
            return False
        if self.SEVERITY_ORDER.get(condition.severity, 0) < self.SEVERITY_ORDER.get(
            self.min_severity, 0
        ):
            return False
        if distance_km > self.max_distance_km:
            return False
        return True


class AlertRuleEngine:
    """
    Evaluates a list of AlertRules against a WeatherCondition.

    Rules are evaluated in order; the first matching rule determines the
    suggested_action. All matching rules contribute to the final alert.

    The default ruleset can be overridden per-operator via a JSON config
    stored in the database (future extension point).
    """

    DEFAULT_RULES: list[AlertRule] = [
        AlertRule(
            name="Tornado / Immediate Danger",
            event_types={"TORNADO"},
            min_severity="WARNING",
            max_distance_km=150,
            suggested_action=(
                "STOP IMMEDIATELY. Move truck to a low-lying area away from bridges. "
                "Leave the vehicle and seek shelter in a sturdy building."
            ),
        ),
        AlertRule(
            name="Critical Wind – High Risk of Overturn",
            event_types={"HIGH_WIND"},
            min_severity="CRITICAL",
            max_distance_km=80,
            suggested_action=(
                "Pull over at nearest safe location. Do not continue until winds subside. "
                "Contact dispatch immediately."
            ),
        ),
        AlertRule(
            name="Wind Warning – Reduce Speed",
            event_types={"HIGH_WIND"},
            min_severity="WARNING",
            max_distance_km=60,
            suggested_action=(
                "Reduce speed to 60 km/h or below. Keep firm grip on the steering wheel. "
                "Watch for debris on road."
            ),
        ),
        AlertRule(
            name="Near-Zero Visibility",
            event_types={"FOG"},
            min_severity="CRITICAL",
            max_distance_km=30,
            suggested_action=(
                "Pull off road completely at next safe exit. Activate hazard lights. "
                "Do not resume until visibility improves."
            ),
        ),
        AlertRule(
            name="Low Visibility Warning",
            event_types={"FOG"},
            min_severity="WARNING",
            max_distance_km=25,
            suggested_action=(
                "Switch on fog lights. Reduce speed by 30%. Increase following distance."
            ),
        ),
        AlertRule(
            name="Flood Warning",
            event_types={"FLOOD"},
            min_severity="WARNING",
            max_distance_km=50,
            suggested_action=(
                "Avoid low-lying roads. Check alternative route with dispatch. "
                "Never attempt to cross flooded roads."
            ),
        ),
        AlertRule(
            name="Black Ice / Freezing",
            event_types={"ICE"},
            min_severity="CRITICAL",
            max_distance_km=60,
            suggested_action=(
                "Reduce speed drastically. Avoid sudden braking or steering. "
                "Increase following distance to 10× normal."
            ),
        ),
        AlertRule(
            name="Heavy Snow",
            event_types={"SNOW"},
            min_severity="WARNING",
            max_distance_km=70,
            suggested_action=(
                "Fit snow chains if not already fitted. Reduce speed. "
                "Confirm route passability with dispatch."
            ),
        ),
        AlertRule(
            name="Severe Storm",
            event_types={"STORM"},
            min_severity="CRITICAL",
            max_distance_km=100,
            suggested_action=(
                "Seek shelter. Avoid open roads and elevated structures. "
                "Contact dispatch for route diversion."
            ),
        ),
        AlertRule(
            name="General Critical Weather",
            event_types=set(),  # matches all types
            min_severity="CRITICAL",
            max_distance_km=100,
            suggested_action=(
                "Exercise extreme caution. Contact dispatch immediately for guidance."
            ),
        ),
        AlertRule(
            name="General Weather Warning",
            event_types=set(),
            min_severity="WARNING",
            max_distance_km=75,
            suggested_action=(
                "Reduce speed and increase following distance. Monitor for further updates."
            ),
        ),
    ]

    def __init__(self, custom_rules: list[AlertRule] = None):
        self.rules = custom_rules if custom_rules is not None else self.DEFAULT_RULES

    def evaluate(
        self, condition: WeatherCondition, distance_km: float
    ) -> Optional[AlertRule]:
        """
        Returns the first matching rule, or None if no rule matches.
        """
        for rule in self.rules:
            if rule.matches(condition, distance_km):
                return rule
        return None



class AlertDispatcher:
    """
    Creates Alert + NotificationLog records and enqueues notification tasks.
    Idempotent: will not duplicate alerts for the same (weather_event, truck) pair.
    """

    def dispatch(self, truck, weather_event, distance_km: float, suggested_action: str):
        from weather_alerts.models import Alert, NotificationLog
        from weather_alerts.tasks import send_push_notification, send_sms_notification

        # Idempotency guard
        alert, created = Alert.objects.get_or_create(
            weather_event=weather_event,
            truck=truck,
            defaults={
                "driver": truck.current_driver,
                "severity": weather_event.severity,
                "distance_km": distance_km,
                "message": self._compose_message(weather_event, distance_km),
                "suggested_action": suggested_action,
                "expires_at": weather_event.valid_until or (
                    timezone.now() + timedelta(hours=6)
                ),
            },
        )

        if not created:
            logger.debug("Alert already exists for event=%s truck=%s", weather_event.id, truck.id)
            return alert

        # Dispatch via available channels
        driver = truck.current_driver
        if driver:
            # Push notification (async via Celery)
            if driver.fcm_token:
                log = NotificationLog.objects.create(
                    alert=alert,
                    channel=NotificationLog.Channel.PUSH,
                    recipient=driver.fcm_token,
                )
                send_push_notification.delay(str(log.id))

            # SMS for CRITICAL alerts
            if weather_event.severity == "CRITICAL" and driver.phone_number:
                log = NotificationLog.objects.create(
                    alert=alert,
                    channel=NotificationLog.Channel.SMS,
                    recipient=driver.phone_number,
                )
                send_sms_notification.delay(str(log.id))

        # Update alert status
        alert.status = Alert.Status.DISPATCHED
        alert.dispatched_at = timezone.now()
        alert.save(update_fields=["status", "dispatched_at"])

        logger.info(
            "Alert dispatched: id=%s severity=%s truck=%s event_type=%s",
            alert.id, alert.severity, truck.registration_number,
            weather_event.event_type,
        )
        return alert

    def _compose_message(self, weather_event, distance_km: float) -> str:
        proximity = (
            "in your immediate area"
            if distance_km < 10
            else f"approximately {distance_km:.0f} km from your location"
        )
        return (
            f"⚠️ [{weather_event.get_severity_display()}] {weather_event.title}\n\n"
            f"A {weather_event.get_event_type_display()} event has been detected {proximity}.\n\n"
            f"{weather_event.description}"
        )



class LocationProcessor:
    """
    Processes an incoming GPS telemetry ping from a truck.

    Steps:
      1. Persist the TruckLocation record.
      2. Update the Truck's last-known position.
      3. Query active WeatherEvents within a search radius.
      4. For each event, measure distance; run AlertRuleEngine.
      5. If a rule matches, delegate to AlertDispatcher.
    """

    SEARCH_RADIUS_KM = 150  # Fetch weather events within this radius of the truck

    def __init__(self):
        self.weather_client = WeatherAPIClient()
        self.rule_engine = AlertRuleEngine()
        self.dispatcher = AlertDispatcher()

    def process(
        self,
        truck_id: str,
        latitude: float,
        longitude: float,
        speed_kmh: float = 0,
        heading: float = 0,
        recorded_at: datetime = None,
    ):
        from weather_alerts.models import Truck, TruckLocation, WeatherEvent

        try:
            truck = Truck.objects.select_related("current_driver").get(id=truck_id)
        except Truck.DoesNotExist:
            logger.error("LocationProcessor: truck %s not found", truck_id)
            return

        recorded_at = recorded_at or timezone.now()

      
        TruckLocation.objects.create(
            truck=truck,
            latitude=latitude,
            longitude=longitude,
            speed_kmh=speed_kmh,
            heading_degrees=heading,
            recorded_at=recorded_at,
        )

     
        Truck.objects.filter(id=truck_id).update(
            last_latitude=latitude,
            last_longitude=longitude,
            last_seen_at=recorded_at,
        )

      
        active_events = WeatherEvent.objects.filter(is_active=True)
        for event in active_events:
            distance_km = haversine_distance_km(
                latitude, longitude, event.center_latitude, event.center_longitude
            )
            if distance_km <= event.radius_km + self.SEARCH_RADIUS_KM:
                self._evaluate_and_dispatch(truck, event, distance_km)

        logger.debug(
            "LocationProcessor: processed ping for truck=%s at (%.4f, %.4f)",
            truck.registration_number, latitude, longitude,
        )

    def _evaluate_and_dispatch(self, truck, event, distance_km: float):
      
        condition = WeatherCondition(
            latitude=event.center_latitude,
            longitude=event.center_longitude,
            event_type=event.event_type,
            severity=event.severity,
            title=event.title,
            description=event.description,
            wind_speed_kmh=event.wind_speed_kmh,
            visibility_m=event.visibility_m,
            precipitation_mm=event.precipitation_mm,
            temperature_c=event.temperature_c,
            radius_km=event.radius_km,
        )
        matched_rule = self.rule_engine.evaluate(condition, distance_km)
        if matched_rule:
            self.dispatcher.dispatch(truck, event, distance_km, matched_rule.suggested_action)
