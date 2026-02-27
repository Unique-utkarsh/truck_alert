"""URL Configuration"""
from django.contrib import admin
from django.urls import path
from weather_alerts.views import (
    TruckLocationUpdateView, TruckAlertListView, AlertListView,
    AlertAcknowledgeView, FleetDashboardView, AlertRuleListCreateView,
    AlertRuleDetailView, TruckListView, trigger_manual_weather_check,
)

urlpatterns = [
    path('admin/', admin.site.urls),
  
    path('api/trucks/<str:truck_id>/location/', TruckLocationUpdateView.as_view(), name='truck-location-update'),
    path('api/trucks/<str:truck_id>/alerts/', TruckAlertListView.as_view(), name='truck-alerts'),
  
    path('api/alerts/', AlertListView.as_view(), name='alert-list'),
    path('api/alerts/<int:alert_id>/acknowledge/', AlertAcknowledgeView.as_view(), name='alert-acknowledge'),
   
    path('api/trucks/', TruckListView.as_view(), name='truck-list'),
    path('api/dashboard/', FleetDashboardView.as_view(), name='fleet-dashboard'),
   
    path('api/rules/', AlertRuleListCreateView.as_view(), name='alert-rule-list'),
    path('api/rules/<int:pk>/', AlertRuleDetailView.as_view(), name='alert-rule-detail'),
    
    path('api/weather/check/', trigger_manual_weather_check, name='weather-check'),
]
