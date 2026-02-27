from django.contrib import admin

# Fleet models (your pasted file)
from fleet_management.models import (
    Operator,
    FleetManager,
    TruckType,
    Truck,
    TruckLocationHistory,
    MaintenanceRecord,
    Route,
    RouteWaypoint,
)
from .models import (
    WeatherEvent,
    TruckWeatherAlert,
    NotificationLog,
    WeatherCache,
    AlertRule,
)

@admin.register(Operator)
class OperatorAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "user", "phone_number", "license_number", "license_expiry", "is_active")
    list_filter = ("is_active",)
    search_fields = ("employee_id", "user__username", "user__first_name", "user__last_name", "phone_number", "license_number")


@admin.register(FleetManager)
class FleetManagerAdmin(admin.ModelAdmin):
    list_display = ("user", "department", "phone_number", "is_active")
    list_filter = ("is_active", "department")
    search_fields = ("user__username", "user__first_name", "user__last_name", "department", "phone_number")


@admin.register(TruckType)
class TruckTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "requires_strict_alerts", "wind_speed_warning_override_kmh", "wind_speed_critical_override_kmh")
    list_filter = ("requires_strict_alerts",)
    search_fields = ("name",)


class MaintenanceRecordInline(admin.TabularInline):
    model = MaintenanceRecord
    extra = 0
    fields = ("maintenance_type", "performed_at", "performed_by", "mileage_at_service", "safety_critical")
    readonly_fields = ("performed_at",)


@admin.register(Truck)
class TruckAdmin(admin.ModelAdmin):
    list_display = ("truck_id", "license_plate", "truck_type", "status", "current_operator", "last_location_update")
    list_filter = ("status", "truck_type")
    search_fields = ("truck_id", "license_plate", "vin", "make", "model")
    inlines = [MaintenanceRecordInline]


@admin.register(MaintenanceRecord)
class MaintenanceRecordAdmin(admin.ModelAdmin):
    list_display = ("truck", "maintenance_type", "performed_at", "performed_by", "safety_critical")
    list_filter = ("maintenance_type", "safety_critical")
    date_hierarchy = "performed_at"


class RouteWaypointInline(admin.TabularInline):
    model = RouteWaypoint
    extra = 1
    fields = ("sequence", "location_name", "latitude", "longitude", "estimated_arrival", "actual_arrival")


@admin.register(Route)
class RouteAdmin(admin.ModelAdmin):
    list_display = ("route_name", "truck", "operator", "status", "estimated_departure", "estimated_arrival", "is_hazmat")
    list_filter = ("status", "is_hazmat")
    search_fields = ("route_name", "origin_name", "destination_name", "truck__truck_id", "truck__license_plate")
    inlines = [RouteWaypointInline]


@admin.register(TruckLocationHistory)
class TruckLocationHistoryAdmin(admin.ModelAdmin):
    list_display = ("truck", "latitude", "longitude", "speed_kmh", "heading_degrees", "recorded_at")
    list_filter = ("truck",)
    date_hierarchy = "recorded_at"

# ---------------- Weather / Alerts Admin ----------------

@admin.register(WeatherEvent)
class WeatherEventAdmin(admin.ModelAdmin):
    # SAFE minimal until we confirm WeatherEvent fields
    list_display = ("id", "__str__")


@admin.register(TruckWeatherAlert)
class TruckWeatherAlertAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "truck",
        "operator",
        "weather_event",
        "severity",
        "is_critical",
        "distance_to_event_km",
        "status",
        "created_at",
        "sent_at",
    )
    list_filter = ("status", "is_critical", "severity")
    search_fields = ("truck__truck_id", "truck__license_plate", "weather_event__title", "weather_event__event_type")
    readonly_fields = ("created_at", "sent_at", "acknowledged_at", "resolved_at")


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = (
        "alert",
        "channel",
        "recipient",
        "status",
        "attempt_number",
        "sent_at",
        "delivered_at",
    )
    list_filter = ("channel", "status")
    search_fields = ("recipient", "provider_message_id")
    readonly_fields = ("sent_at",)


@admin.register(WeatherCache)
class WeatherCacheAdmin(admin.ModelAdmin):
    list_display = ("id", "__str__")


@admin.register(AlertRule)
class AlertRuleAdmin(admin.ModelAdmin):
    list_display = ("id", "__str__")