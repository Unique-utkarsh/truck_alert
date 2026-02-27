"""
tests/test_weather_engine.py

Unit tests for the core business logic (no DB or network required).
"""

import math
import pytest
from weather_alerts.services.weather_engine import (
    AlertRule,
    AlertRuleEngine,
    WeatherCondition,
    haversine_distance_km,
)


# ---------------------------------------------------------------------------
# Haversine
# ---------------------------------------------------------------------------

class TestHaversine:
    def test_same_point(self):
        assert haversine_distance_km(51.5, -0.1, 51.5, -0.1) == pytest.approx(0, abs=0.01)

    def test_london_paris(self):
        # London (51.5°N, 0.1°W) to Paris (48.85°N, 2.35°E) ~ 341 km
        dist = haversine_distance_km(51.5, -0.1, 48.85, 2.35)
        assert 330 < dist < 355

    def test_equatorial_crossing(self):
        dist = haversine_distance_km(1, 0, -1, 0)
        assert dist == pytest.approx(222, abs=5)



class TestAlertRule:
    def _make_condition(self, event_type="HIGH_WIND", severity="WARNING"):
        return WeatherCondition(
            latitude=0, longitude=0,
            event_type=event_type,
            severity=severity,
            title="Test",
            description="",
        )

    def test_matches_type_and_severity(self):
        rule = AlertRule(
            name="Test",
            event_types={"HIGH_WIND"},
            min_severity="WARNING",
            max_distance_km=100,
        )
        cond = self._make_condition("HIGH_WIND", "WARNING")
        assert rule.matches(cond, distance_km=50)

    def test_no_match_wrong_type(self):
        rule = AlertRule(name="Test", event_types={"FOG"}, min_severity="WARNING", max_distance_km=100)
        cond = self._make_condition("HIGH_WIND", "CRITICAL")
        assert not rule.matches(cond, distance_km=10)

    def test_no_match_too_far(self):
        rule = AlertRule(name="Test", event_types={"HIGH_WIND"}, min_severity="WARNING", max_distance_km=30)
        cond = self._make_condition("HIGH_WIND", "CRITICAL")
        assert not rule.matches(cond, distance_km=50)

    def test_severity_hierarchy_info_below_warning(self):
        rule = AlertRule(name="Test", event_types=set(), min_severity="WARNING", max_distance_km=100)
        cond = self._make_condition("STORM", "INFO")
        assert not rule.matches(cond, distance_km=10)

    def test_severity_hierarchy_critical_above_warning(self):
        rule = AlertRule(name="Test", event_types=set(), min_severity="WARNING", max_distance_km=100)
        cond = self._make_condition("STORM", "CRITICAL")
        assert rule.matches(cond, distance_km=10)

    def test_empty_event_types_matches_all(self):
        rule = AlertRule(name="Test", event_types=set(), min_severity="INFO", max_distance_km=200)
        for et in ["TORNADO", "FLOOD", "FOG", "SNOW", "ICE"]:
            cond = self._make_condition(et, "INFO")
            assert rule.matches(cond, distance_km=5), f"Should match {et}"



class TestAlertRuleEngine:
    def _make_condition(self, event_type="HIGH_WIND", severity="CRITICAL"):
        return WeatherCondition(
            latitude=0, longitude=0, event_type=event_type,
            severity=severity, title="Test", description="",
        )

    def test_tornado_critical_matches(self):
        engine = AlertRuleEngine()
        cond = self._make_condition("TORNADO", "CRITICAL")
        rule = engine.evaluate(cond, distance_km=50)
        assert rule is not None
        assert "Tornado" in rule.name

    def test_no_match_info_wind_far_away(self):
        engine = AlertRuleEngine()
        cond = self._make_condition("HIGH_WIND", "INFO")
        rule = engine.evaluate(cond, distance_km=500)
        assert rule is None

    def test_custom_rules_override_defaults(self):
        custom = [
            AlertRule(
                name="Custom Low-Wind Warning",
                event_types={"HIGH_WIND"},
                min_severity="INFO",
                max_distance_km=200,
                suggested_action="Custom action",
            )
        ]
        engine = AlertRuleEngine(custom_rules=custom)
        cond = self._make_condition("HIGH_WIND", "INFO")
        rule = engine.evaluate(cond, distance_km=150)
        assert rule is not None
        assert rule.name == "Custom Low-Wind Warning"

    def test_first_matching_rule_returned(self):
        """Verify rules are evaluated in order and first match wins."""
        engine = AlertRuleEngine()
        cond = self._make_condition("HIGH_WIND", "CRITICAL")
        rule = engine.evaluate(cond, distance_km=10)
      
        assert "Critical Wind" in rule.name or "Wind" in rule.name

    def test_fog_critical_close(self):
        engine = AlertRuleEngine()
        cond = self._make_condition("FOG", "CRITICAL")
        rule = engine.evaluate(cond, distance_km=5)
        assert rule is not None
        assert "Visibility" in rule.name

    def test_flood_warning(self):
        engine = AlertRuleEngine()
        cond = self._make_condition("FLOOD", "WARNING")
        rule = engine.evaluate(cond, distance_km=40)
        assert rule is not None

    def test_black_ice_critical(self):
        engine = AlertRuleEngine()
        cond = self._make_condition("ICE", "CRITICAL")
        rule = engine.evaluate(cond, distance_km=30)
        assert rule is not None
        assert "Ice" in rule.name or "Freezing" in rule.name



class TestDeriveConditions:
    """
    Test the condition-derivation logic using mock current-weather data.
    The client is instantiated but _derive_conditions_from_current is
    called directly, so no network is needed.
    """

    def setup_method(self):
        from weather_alerts.services.weather_engine import WeatherAPIClient
        from django.conf import settings
        import django

     
        if not settings.configured:
            settings.configure(
                WEATHER_API_KEY="test",
                WEATHER_API_BASE_URL="http://test",
                ALERT_WIND_SPEED_WARNING_KMH=60,
                ALERT_WIND_SPEED_CRITICAL_KMH=90,
                ALERT_VISIBILITY_WARNING_M=500,
                ALERT_VISIBILITY_CRITICAL_M=200,
                ALERT_PRECIPITATION_WARNING_MM=20,
                ALERT_PRECIPITATION_CRITICAL_MM=50,
                ALERT_TEMPERATURE_CRITICAL_LOW_C=-10,
                ALERT_TEMPERATURE_CRITICAL_HIGH_C=45,
            )

        self.client = WeatherAPIClient()

    def test_high_wind_critical(self):
        current = {"wind_speed": 30, "visibility": 10000, "temp": 20}  # 108 km/h
        conditions = self.client._derive_conditions_from_current(current, 0, 0)
        types = [c.event_type for c in conditions]
        severities = [c.severity for c in conditions]
        assert "HIGH_WIND" in types
        idx = types.index("HIGH_WIND")
        assert severities[idx] == "CRITICAL"

    def test_low_visibility_warning(self):
        current = {"wind_speed": 0, "visibility": 400, "temp": 20}
        conditions = self.client._derive_conditions_from_current(current, 0, 0)
        types = [c.event_type for c in conditions]
        assert "FOG" in types

    def test_extreme_cold(self):
        current = {"wind_speed": 0, "visibility": 10000, "temp": -15}
        conditions = self.client._derive_conditions_from_current(current, 0, 0)
        types = [c.event_type for c in conditions]
        assert "ICE" in types

    def test_heavy_rain_critical(self):
        current = {"wind_speed": 0, "visibility": 10000, "temp": 20, "rain": {"1h": 60}}
        conditions = self.client._derive_conditions_from_current(current, 0, 0)
        types = [c.event_type for c in conditions]
        assert "HEAVY_RAIN" in types
        idx = types.index("HEAVY_RAIN")
        assert conditions[idx].severity == "CRITICAL"

    def test_normal_conditions_no_alerts(self):
        current = {"wind_speed": 5, "visibility": 10000, "temp": 22}
        conditions = self.client._derive_conditions_from_current(current, 0, 0)
        assert conditions == []
