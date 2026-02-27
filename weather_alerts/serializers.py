"""DRF Serializers for Weather Alert System"""
from rest_framework import serializers
from fleet_management.models import Truck, Operator
from weather_alerts.models import TruckWeatherAlert, WeatherEvent, AlertRule


class LocationUpdateSerializer(serializers.Serializer):
    latitude = serializers.FloatField(min_value=-90, max_value=90)
    longitude = serializers.FloatField(min_value=-180, max_value=180)
    speed_kmh = serializers.FloatField(required=False, allow_null=True)
    heading_degrees = serializers.FloatField(required=False, allow_null=True, min_value=0, max_value=360)
    timestamp = serializers.DateTimeField(required=False)


class OperatorSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    class Meta:
        model = Operator
        fields = ['id', 'employee_id', 'full_name', 'phone_number', 'preferred_notification_channel']
    def get_full_name(self, obj):
        return obj.user.get_full_name()


class TruckSerializer(serializers.ModelSerializer):
    current_operator = OperatorSerializer(read_only=True)
    truck_type_name = serializers.CharField(source='truck_type.name', read_only=True)
    fleet_manager_name = serializers.SerializerMethodField()
    active_alert_count = serializers.SerializerMethodField()
    class Meta:
        model = Truck
        fields = ['id', 'truck_id', 'license_plate', 'truck_type_name', 'fleet_manager_name',
                  'current_operator', 'current_latitude', 'current_longitude', 'last_location_update',
                  'status', 'year', 'make', 'model', 'active_alert_count']
    def get_fleet_manager_name(self, obj):
        return obj.fleet_manager.user.get_full_name() if obj.fleet_manager else None
    def get_active_alert_count(self, obj):
        return obj.weather_alerts.filter(status__in=['pending', 'sent', 'acknowledged']).count()


class WeatherEventSerializer(serializers.ModelSerializer):
    severity_label = serializers.CharField(source='get_severity_display', read_only=True)
    event_type_label = serializers.CharField(source='get_event_type_display', read_only=True)
    class Meta:
        model = WeatherEvent
        fields = ['id', 'event_type', 'event_type_label', 'severity', 'severity_label',
                  'title', 'description', 'center_latitude', 'center_longitude',
                  'affected_radius_km', 'wind_speed_kmh', 'visibility_meters',
                  'temperature_celsius', 'event_start', 'is_active']


class TruckWeatherAlertSerializer(serializers.ModelSerializer):
    weather_event = WeatherEventSerializer(read_only=True)
    truck_id = serializers.CharField(source='truck.truck_id', read_only=True)
    operator_name = serializers.SerializerMethodField()
    severity_label = serializers.CharField(source='get_severity_display', read_only=True)
    class Meta:
        model = TruckWeatherAlert
        fields = ['id', 'truck_id', 'operator_name', 'weather_event', 'severity', 'severity_label',
                  'is_critical', 'alert_message', 'recommended_action', 'alternate_route_suggested',
                  'truck_latitude_at_alert', 'truck_longitude_at_alert', 'distance_to_event_km',
                  'status', 'created_at', 'sent_at', 'acknowledged_at']
    def get_operator_name(self, obj):
        return obj.operator.user.get_full_name() if obj.operator else None


class AlertRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertRule
        fields = ['id', 'name', 'description', 'condition_type', 'threshold_warning',
                  'threshold_critical', 'threshold_comparison', 'weather_event_type',
                  'applies_to_all_trucks', 'applies_to_hazmat_only', 'truck_type_filter',
                  'is_active', 'created_at', 'updated_at']
        read_only_fields = ['created_at', 'updated_at']
