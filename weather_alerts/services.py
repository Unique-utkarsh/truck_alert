"""
Weather Alert Services
Core business logic for:
1. Fetching weather data (with caching)
2. Evaluating alert rules against conditions
3. Generating alert messages
4. Calculating distances between truck and weather events
"""
import math
import logging
from decimal import Decimal
from datetime import timedelta
from typing import Optional

import requests
from django.conf import settings
from django.utils import timezone

from .models import WeatherEvent, WeatherCache, AlertRule, TruckWeatherAlert

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Distance Calculations
# ---------------------------------------------------------------------------

def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculate the great-circle distance between two points in kilometers.
    Uses Haversine formula.
    """
    R = 6371  # Earth's radius in km
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ---------------------------------------------------------------------------
# Weather Data Fetching with Cache
# ---------------------------------------------------------------------------

def get_grid_cell(lat: float, lng: float) -> tuple:
    """Round lat/lng to 0.1 degree grid (approx 11km cells)."""
    return round(lat, 1), round(lng, 1)


def fetch_weather_for_location(lat: float, lng: float) -> dict:
    """
    Fetch current weather + alerts for a lat/lng.
    Uses database cache (5-min TTL) to minimize API calls.
    Returns combined weather dict with 'current' and 'alerts' keys.
    """
    grid_lat, grid_lng = get_grid_cell(lat, lng)

    # Check cache first
    try:
        cache = WeatherCache.objects.get(
            grid_lat=Decimal(str(grid_lat)),
            grid_lng=Decimal(str(grid_lng))
        )
        if cache.is_fresh():
            logger.debug(f"Weather cache hit for ({grid_lat}, {grid_lng})")
            return {'current': cache.weather_data, 'alerts': cache.alerts_data}
    except WeatherCache.DoesNotExist:
        pass

    # Cache miss - fetch from API
    logger.info(f"Fetching weather from API for ({grid_lat}, {grid_lng})")
    weather_data = _call_weather_api(lat, lng)
    alerts_data = weather_data.pop('alerts', [])

    # Save/update cache with 5-minute expiry
    expires = timezone.now() + timedelta(minutes=5)
    WeatherCache.objects.update_or_create(
        grid_lat=Decimal(str(grid_lat)),
        grid_lng=Decimal(str(grid_lng)),
        defaults={
            'weather_data': weather_data,
            'alerts_data': alerts_data,
            'fetched_at': timezone.now(),
            'expires_at': expires,
        }
    )

    return {'current': weather_data, 'alerts': alerts_data}


def _call_weather_api(lat: float, lng: float) -> dict:
    """
    Call OpenWeatherMap One Call API 3.0.
    Returns normalized weather dict.
    Falls back to simulated data if API key not configured.
    """
    api_key = settings.WEATHER_API_KEY
    if not api_key or api_key == 'your-openweathermap-api-key':
        return _simulate_weather_data(lat, lng)

    try:
        url = settings.WEATHER_API_ALERTS_URL
        params = {
            'lat': lat,
            'lon': lng,
            'appid': api_key,
            'units': 'metric',
            'exclude': 'minutely,hourly,daily',
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        return _normalize_api_response(data)
    except requests.RequestException as e:
        logger.error(f"Weather API call failed: {e}")
        return _simulate_weather_data(lat, lng)


def _normalize_api_response(data: dict) -> dict:
    """
    Normalize OpenWeatherMap One Call API response to our internal format.
    """
    current = data.get('current', {})
    weather_cond = current.get('weather', [{}])[0]

    normalized = {
        'temperature_celsius': current.get('temp'),
        'feels_like_celsius': current.get('feels_like'),
        'humidity_percent': current.get('humidity'),
        'wind_speed_kmh': (current.get('wind_speed') or 0) * 3.6,  # m/s to km/h
        'wind_gust_kmh': (current.get('wind_gust') or 0) * 3.6,
        'visibility_meters': current.get('visibility'),
        'rain_mmh': current.get('rain', {}).get('1h', 0),
        'snow_mmh': current.get('snow', {}).get('1h', 0),
        'weather_id': weather_cond.get('id'),
        'weather_main': weather_cond.get('main', ''),
        'weather_description': weather_cond.get('description', ''),
        'dt': current.get('dt'),
        # National Weather Service alerts
        'alerts': [
            {
                'sender': a.get('sender_name', ''),
                'event': a.get('event', ''),
                'start': a.get('start'),
                'end': a.get('end'),
                'description': a.get('description', ''),
                'tags': a.get('tags', []),
            }
            for a in data.get('alerts', [])
        ]
    }
    return normalized


def _simulate_weather_data(lat: float, lng: float) -> dict:
    """
    Simulated weather data for development/testing.
    Returns normal conditions by default.
    """
    import random
    # Add some randomness to simulate real-world variety
    base_wind = 30 + random.uniform(-20, 40)
    base_rain = max(0, random.uniform(-5, 30))
    return {
        'temperature_celsius': 15 + random.uniform(-20, 20),
        'feels_like_celsius': 12,
        'humidity_percent': 60 + random.uniform(-20, 30),
        'wind_speed_kmh': base_wind,
        'wind_gust_kmh': base_wind * 1.3,
        'visibility_meters': 8000 + random.uniform(-7000, 2000),
        'rain_mmh': base_rain,
        'snow_mmh': 0,
        'weather_id': 800,
        'weather_main': 'Clear',
        'weather_description': 'clear sky',
        'dt': int(timezone.now().timestamp()),
        'alerts': [],
    }


# ---------------------------------------------------------------------------
# Alert Rule Evaluation Engine
# ---------------------------------------------------------------------------

class AlertEvaluator:
    """
    Evaluates weather conditions against alert rules to determine
    whether a truck should receive an alert, and at what severity.
    """

    # Default thresholds (can be overridden via AlertRule DB records)
    DEFAULT_THRESHOLDS = {
        'wind_speed': {'warning': 60, 'critical': 90},        # km/h
        'visibility': {'warning': 500, 'critical': 100},       # meters (lower = worse)
        'rain_intensity': {'warning': 20, 'critical': 50},     # mm/h
        'snow_intensity': {'warning': 5, 'critical': 15},      # mm/h
        'temperature': {'warning': 2, 'critical': -5},         # Celsius (ice risk, lower = worse)
    }

    # Weather condition IDs from OpenWeatherMap that map to severity
    # https://openweathermap.org/weather-conditions
    OWM_SEVERE_WEATHER_IDS = {
        # Thunderstorm with heavy rain/hail = severity 4
        range(200, 210): ('thunderstorm', 3),
        range(210, 222): ('thunderstorm', 4),
        # Drizzle - advisory
        range(300, 322): ('heavy_rain', 1),
        # Rain
        range(500, 502): ('heavy_rain', 2),
        range(502, 505): ('heavy_rain', 3),
        range(511, 512): ('freezing_rain', 4),
        range(520, 532): ('heavy_rain', 2),
        # Snow
        range(600, 602): ('heavy_snow', 2),
        range(602, 603): ('blizzard', 4),
        range(611, 616): ('ice_storm', 3),
        range(620, 623): ('heavy_snow', 3),
        # Atmosphere
        range(711, 712): ('dust_storm', 2),
        range(721, 722): ('dense_fog', 2),
        range(731, 732): ('dust_storm', 3),
        range(741, 742): ('dense_fog', 3),
        range(751, 762): ('dust_storm', 3),
        # Extreme
        range(900, 901): ('tornado', 5),
        range(902, 903): ('hurricane', 5),
        range(906, 907): ('hail', 4),
    }

    def __init__(self, truck, weather_data: dict):
        self.truck = truck
        self.weather = weather_data
        self.active_rules = list(AlertRule.objects.filter(is_active=True))

    def evaluate(self) -> Optional[dict]:
        """
        Run all applicable rules against current conditions.
        Returns the highest-severity alert dict, or None if no alert needed.
        """
        triggered_alerts = []

        # 1. Check numeric threshold rules
        triggered_alerts.extend(self._check_numeric_rules())

        # 2. Check NWS / provider alerts embedded in weather data
        triggered_alerts.extend(self._check_provider_alerts())

        # 3. Check OpenWeatherMap weather condition codes
        triggered_alerts.extend(self._check_condition_codes())

        if not triggered_alerts:
            return None

        # Sort by severity descending and take worst
        triggered_alerts.sort(key=lambda x: x['severity'], reverse=True)
        worst = triggered_alerts[0]

        # Apply truck-type specific overrides
        worst = self._apply_truck_type_overrides(worst)

        return worst

    def _check_numeric_rules(self) -> list:
        alerts = []
        w = self.weather

        conditions_to_check = {
            'wind_speed': w.get('wind_speed_kmh', 0),
            'visibility': w.get('visibility_meters', 10000),
            'rain_intensity': w.get('rain_mmh', 0),
            'snow_intensity': w.get('snow_mmh', 0),
            'temperature': w.get('temperature_celsius', 20),
        }

        # Get rules from DB (or fall back to defaults)
        db_rules = {r.condition_type: r for r in self.active_rules
                    if r.condition_type in conditions_to_check and self._rule_applies(r)}

        for condition, value in conditions_to_check.items():
            if value is None:
                continue

            # Use DB rule if available, else defaults
            if condition in db_rules:
                rule = db_rules[condition]
                warn_thresh = rule.threshold_warning
                crit_thresh = rule.threshold_critical
                comparison = rule.threshold_comparison
            else:
                defaults = self.DEFAULT_THRESHOLDS.get(condition, {})
                warn_thresh = defaults.get('warning')
                crit_thresh = defaults.get('critical')
                # visibility and temperature use 'less than' logic
                comparison = 'lt' if condition in ('visibility', 'temperature') else 'gt'

            if warn_thresh is None:
                continue

            def exceeds(val, thresh, comp):
                if comp == 'gt':
                    return val > thresh
                return val < thresh  # lt

            severity = None
            event_type = self._condition_to_event_type(condition, value)

            if crit_thresh and exceeds(value, crit_thresh, comparison):
                severity = 4
            elif exceeds(value, warn_thresh, comparison):
                severity = 3

            if severity:
                alerts.append({
                    'event_type': event_type,
                    'severity': severity,
                    'condition_type': condition,
                    'measured_value': value,
                    'threshold': crit_thresh if severity >= 4 else warn_thresh,
                })

        return alerts

    def _check_provider_alerts(self) -> list:
        alerts = []
        for provider_alert in self.weather.get('alerts', []):
            event_name = provider_alert.get('event', '').lower()
            severity = 4  # NWS alerts are serious by default

            # Map NWS event names to severity
            if any(word in event_name for word in ['tornado', 'hurricane', 'typhoon']):
                severity = 5
            elif any(word in event_name for word in ['warning', 'blizzard', 'ice storm']):
                severity = 4
            elif any(word in event_name for word in ['watch', 'advisory']):
                severity = 2

            event_type = self._map_nws_event_to_type(event_name)
            alerts.append({
                'event_type': event_type,
                'severity': severity,
                'condition_type': 'weather_event_type',
                'provider_event': provider_alert.get('event'),
                'description': provider_alert.get('description', ''),
            })

        return alerts

    def _check_condition_codes(self) -> list:
        alerts = []
        weather_id = self.weather.get('weather_id')
        if not weather_id:
            return alerts

        for id_range, (event_type, severity) in self.OWM_SEVERE_WEATHER_IDS.items():
            if weather_id in id_range:
                alerts.append({
                    'event_type': event_type,
                    'severity': severity,
                    'condition_type': 'weather_event_type',
                    'weather_id': weather_id,
                })
                break

        return alerts

    def _rule_applies(self, rule: AlertRule) -> bool:
        """Check if a rule applies to the current truck."""
        if rule.applies_to_hazmat_only:
            active_route = self.truck.routes.filter(status='active').first()
            if not active_route or not active_route.is_hazmat:
                return False

        if rule.truck_type_filter.exists():
            if self.truck.truck_type not in rule.truck_type_filter.all():
                return False

        return True

    def _apply_truck_type_overrides(self, alert: dict) -> dict:
        """Apply truck-type specific threshold overrides."""
        truck_type = self.truck.truck_type
        if alert.get('condition_type') == 'wind_speed':
            if truck_type.wind_speed_critical_override_kmh:
                measured = alert.get('measured_value', 0)
                if measured > truck_type.wind_speed_critical_override_kmh:
                    alert['severity'] = min(5, alert['severity'] + 1)
        return alert

    @staticmethod
    def _condition_to_event_type(condition: str, value: float) -> str:
        mapping = {
            'wind_speed': 'high_wind',
            'visibility': 'dense_fog',
            'rain_intensity': 'heavy_rain',
            'snow_intensity': 'heavy_snow',
            'temperature': 'ice_storm',
        }
        return mapping.get(condition, 'advisory')

    @staticmethod
    def _map_nws_event_to_type(event_name: str) -> str:
        if 'tornado' in event_name:
            return 'tornado'
        if 'hurricane' in event_name or 'typhoon' in event_name:
            return 'hurricane'
        if 'blizzard' in event_name or 'winter storm' in event_name:
            return 'blizzard'
        if 'snow' in event_name:
            return 'heavy_snow'
        if 'flood' in event_name:
            return 'flash_flood'
        if 'wind' in event_name:
            return 'high_wind'
        if 'fog' in event_name:
            return 'dense_fog'
        if 'ice' in event_name or 'freezing' in event_name:
            return 'ice_storm'
        if 'thunder' in event_name:
            return 'thunderstorm'
        return 'advisory'


# ---------------------------------------------------------------------------
# Alert Message Generator
# ---------------------------------------------------------------------------

class AlertMessageGenerator:
    """
    Generates human-readable alert messages and recommended actions
    tailored to the driver and conditions.
    """

    SEVERITY_PREFIXES = {
        1: "ADVISORY",
        2: "WEATHER WATCH",
        3: "⚠️ WARNING",
        4: "🚨 CRITICAL ALERT",
        5: "🆘 EXTREME DANGER",
    }

    RECOMMENDED_ACTIONS = {
        'tornado': "SEEK SHELTER IMMEDIATELY. Do not attempt to outrun a tornado in your truck. "
                   "Leave the vehicle and find a low-lying area or sturdy shelter.",
        'hurricane': "EVACUATE the area immediately per local authority instructions. "
                     "Do not drive into the storm. Contact dispatch for safe route.",
        'blizzard': "STOP driving if visibility drops below 50m. Pull off the road completely. "
                    "Contact dispatch and await clearance.",
        'high_wind': "Reduce speed significantly. Be alert for crosswinds especially on bridges "
                     "and overpasses. Pull off if gusts exceed 90 km/h.",
        'ice_storm': "REDUCE SPEED. Allow 10x normal stopping distance. Avoid sudden braking "
                     "or sharp turns. If road is icy, pull over safely.",
        'freezing_rain': "EXTREME CAUTION - roads may become immediately slippery. "
                          "Reduce speed to 30 km/h or below. Consider stopping.",
        'dense_fog': "Reduce speed, use fog lights, increase following distance. "
                     "If visibility below 100m, pull off road and wait.",
        'flash_flood': "Do NOT drive through flooded roads. Turn around, don't drown. "
                        "Contact dispatch for alternate route immediately.",
        'heavy_rain': "Reduce speed and increase following distance. "
                       "Watch for standing water and reduced braking.",
        'heavy_snow': "Reduce speed significantly. Use chains if required. "
                       "Contact dispatch if roads become impassable.",
        'hail': "Pull under shelter or off road immediately to protect cargo and vehicle. "
                 "Large hail can damage windshields.",
        'thunderstorm': "Avoid parking under trees or tall structures. "
                          "Stay in vehicle - it provides lightning protection. Reduce speed.",
        'dust_storm': "Pull completely off the road, turn off lights, apply brakes and wait. "
                       "Do not follow tail lights - you may drive into stopped vehicles.",
        'advisory': "Be aware of changing weather conditions. Monitor updates and "
                     "adjust driving to conditions.",
    }

    def generate(self, truck, alert_data: dict, weather: dict) -> dict:
        """Generate full alert message and action for a truck."""
        event_type = alert_data.get('event_type', 'advisory')
        severity = alert_data.get('severity', 1)
        prefix = self.SEVERITY_PREFIXES.get(severity, 'ALERT')

        # Build message
        driver_name = "Driver"
        if truck.current_operator:
            driver_name = truck.current_operator.user.first_name or "Driver"

        # Build condition string
        conditions = []
        if weather.get('wind_speed_kmh', 0) > 40:
            conditions.append(f"Winds {weather['wind_speed_kmh']:.0f} km/h")
        if weather.get('wind_gust_kmh', 0) > 50:
            conditions.append(f"gusts to {weather['wind_gust_kmh']:.0f} km/h")
        if weather.get('visibility_meters') and weather['visibility_meters'] < 5000:
            vis_km = weather['visibility_meters'] / 1000
            conditions.append(f"visibility {vis_km:.1f} km")
        if weather.get('rain_mmh', 0) > 5:
            conditions.append(f"rainfall {weather['rain_mmh']:.1f} mm/h")
        if weather.get('snow_mmh', 0) > 0:
            conditions.append(f"snowfall {weather['snow_mmh']:.1f} mm/h")
        if weather.get('temperature_celsius') is not None and weather['temperature_celsius'] < 3:
            conditions.append(f"temperature {weather['temperature_celsius']:.1f}°C (ice risk)")

        condition_str = ", ".join(conditions) if conditions else "adverse weather conditions"

        message = (
            f"{prefix} | Truck {truck.truck_id}\n"
            f"Attention {driver_name}: {condition_str} detected in your area.\n"
            f"Event: {alert_data.get('provider_event', event_type.replace('_', ' ').title())}"
        )

        recommended_action = self.RECOMMENDED_ACTIONS.get(event_type, self.RECOMMENDED_ACTIONS['advisory'])

        # Add hazmat note
        active_route = truck.routes.filter(status='active').first()
        if active_route and active_route.is_hazmat:
            recommended_action += (
                " NOTE: You are carrying hazardous materials. "
                "Stricter protocols apply - contact dispatch immediately."
            )

        return {
            'alert_message': message,
            'recommended_action': recommended_action,
            'alternate_route_suggested': severity >= 3,
        }


# ---------------------------------------------------------------------------
# Main Alert Processing Service
# ---------------------------------------------------------------------------

class WeatherAlertService:
    """
    Orchestrates weather checking for a fleet truck and creates alerts as needed.
    """

    def process_truck(self, truck) -> Optional[TruckWeatherAlert]:
        """
        Check weather for a truck's current location and create an alert if needed.
        Returns the created TruckWeatherAlert or None.
        """
        if not truck.has_valid_location:
            logger.warning(f"Truck {truck.truck_id} has no location data, skipping")
            return None

        lat = float(truck.current_latitude)
        lng = float(truck.current_longitude)

        # Fetch weather (cached)
        weather_result = fetch_weather_for_location(lat, lng)
        weather_data = weather_result['current']
        # Merge provider alerts into weather_data for evaluator
        weather_data['alerts'] = weather_result.get('alerts', [])

        # Evaluate rules
        evaluator = AlertEvaluator(truck, weather_data)
        alert_trigger = evaluator.evaluate()

        if not alert_trigger:
            return None

        severity = alert_trigger['severity']

        # Check if we already have an active alert for this event type (avoid spam)
        event_type = alert_trigger['event_type']
        existing = TruckWeatherAlert.objects.filter(
            truck=truck,
            weather_event__event_type=event_type,
            weather_event__is_active=True,
            status__in=['pending', 'sent', 'acknowledged']
        ).first()

        if existing and existing.severity >= severity:
            # Already have an equal or worse alert, no need to duplicate
            return None

        # Create WeatherEvent record
        event = WeatherEvent.objects.create(
            event_type=event_type,
            severity=severity,
            title=f"{event_type.replace('_', ' ').title()} - {truck.truck_id} area",
            description=alert_trigger.get('description', ''),
            center_latitude=truck.current_latitude,
            center_longitude=truck.current_longitude,
            affected_radius_km=50,
            wind_speed_kmh=weather_data.get('wind_speed_kmh'),
            wind_gust_kmh=weather_data.get('wind_gust_kmh'),
            precipitation_mmh=weather_data.get('rain_mmh') or weather_data.get('snow_mmh'),
            visibility_meters=weather_data.get('visibility_meters'),
            temperature_celsius=weather_data.get('temperature_celsius'),
            event_start=timezone.now(),
            is_active=True,
        )

        # Generate message
        msg_gen = AlertMessageGenerator()
        msg_data = msg_gen.generate(truck, alert_trigger, weather_data)

        # Create truck alert
        alert = TruckWeatherAlert.objects.create(
            truck=truck,
            operator=truck.current_operator,
            weather_event=event,
            route=truck.routes.filter(status='active').first(),
            severity=severity,
            is_critical=severity >= 3,
            alert_message=msg_data['alert_message'],
            recommended_action=msg_data['recommended_action'],
            alternate_route_suggested=msg_data['alternate_route_suggested'],
            truck_latitude_at_alert=truck.current_latitude,
            truck_longitude_at_alert=truck.current_longitude,
            distance_to_event_km=0,  # Event is at truck's location
        )

        logger.info(f"Created alert {alert.id} for truck {truck.truck_id}, severity {severity}")
        return alert
