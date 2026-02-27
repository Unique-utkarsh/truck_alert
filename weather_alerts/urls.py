from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    TelemetryIngestView,
    ActiveAlertListView,
    AlertAcknowledgeView,
    WeatherEventViewSet,
    TruckViewSet,
    DriverViewSet,
    RouteViewSet,
    MaintenanceRecordViewSet,
    FleetDashboardView,
)

router = DefaultRouter()
router.register(r"trucks", TruckViewSet, basename="truck")
router.register(r"drivers", DriverViewSet, basename="driver")
router.register(r"routes", RouteViewSet, basename="route")
router.register(r"maintenance", MaintenanceRecordViewSet, basename="maintenance")
router.register(r"weather-events", WeatherEventViewSet, basename="weather-event")

urlpatterns = [
    path("", include(router.urls)),
    path("telemetry/", TelemetryIngestView.as_view(), name="telemetry-ingest"),
    path("alerts/active/", ActiveAlertListView.as_view(), name="alert-active-list"),
    path("alerts/<uuid:alert_id>/acknowledge/", AlertAcknowledgeView.as_view(), name="alert-acknowledge"),
    path("dashboard/", FleetDashboardView.as_view(), name="fleet-dashboard"),
]
