"""
Weather Alert Models
"""
from django.db import models
from django.utils import timezone


class WeatherEvent(models.Model):
    EVENT_TYPE_CHOICES = [
        ('thunderstorm', 'Thunderstorm'),
        ('tornado', 'Tornado Warning'),
        ('hurricane', 'Hurricane / Tropical Storm'),
        ('blizzard', 'Blizzard'),
        ('heavy_snow', 'Heavy Snowfall'),
        ('heavy_rain', 'Heavy Rain'),
        ('flash_flood', 'Flash Flood'),
        ('high_wind', 'High Wind'),
        ('ice_storm', 'Ice Storm'),
        ('hail', 'Hail'),
        ('dense_fog', 'Dense Fog'),
        ('dust_storm', 'Dust Storm'),
        ('extreme_heat', 'Extreme Heat'),
        ('freezing_rain', 'Freezing Rain'),
        ('advisory', 'General Advisory'),
    ]
    SEVERITY_CHOICES = [
        (1, 'Advisory - Informational'),
        (2, 'Watch - Be Prepared'),
        (3, 'Warning - Take Action'),
        (4, 'Critical - Immediate Danger'),
        (5, 'Extreme - Life Threatening'),
    ]
    event_type = models.CharField(max_length=30, choices=EVENT_TYPE_CHOICES)
    severity = models.IntegerField(choices=SEVERITY_CHOICES)
    title = models.CharField(max_length=200)
    description = models.TextField()
    center_latitude = models.DecimalField(max_digits=9, decimal_places=6)
    center_longitude = models.DecimalField(max_digits=9, decimal_places=6)
    affected_radius_km = models.FloatField()
    wind_speed_kmh = models.FloatField(null=True, blank=True)
    wind_gust_kmh = models.FloatField(null=True, blank=True)
    precipitation_mmh = models.FloatField(null=True, blank=True)
    visibility_meters = models.FloatField(null=True, blank=True)
    temperature_celsius = models.FloatField(null=True, blank=True)
    humidity_percent = models.FloatField(null=True, blank=True)
    event_start = models.DateTimeField()
    event_end = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    external_event_id = models.CharField(max_length=100, blank=True)
    source = models.CharField(max_length=50, default='openweathermap')
    fetched_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"[Sev {self.severity}] {self.title}"

    @property
    def is_critical(self):
        return self.severity >= 3

    class Meta:
        ordering = ['-severity', '-event_start']
        indexes = [
            models.Index(fields=['is_active', '-severity']),
        ]


class TruckWeatherAlert(models.Model):
    ALERT_STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('sent', 'Sent'),
        ('acknowledged', 'Acknowledged'),
        ('resolved', 'Resolved'),
        ('failed', 'Failed'),
    ]
    truck = models.ForeignKey('fleet_management.Truck', on_delete=models.CASCADE, related_name='weather_alerts')
    operator = models.ForeignKey('fleet_management.Operator', on_delete=models.SET_NULL, null=True,
                                  related_name='received_alerts')
    weather_event = models.ForeignKey(WeatherEvent, on_delete=models.CASCADE, related_name='truck_alerts')
    route = models.ForeignKey('fleet_management.Route', on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='weather_alerts')
    severity = models.IntegerField(choices=WeatherEvent.SEVERITY_CHOICES)
    is_critical = models.BooleanField(default=False)
    alert_message = models.TextField()
    recommended_action = models.TextField()
    alternate_route_suggested = models.BooleanField(default=False)
    truck_latitude_at_alert = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    truck_longitude_at_alert = models.DecimalField(max_digits=9, decimal_places=6, null=True)
    distance_to_event_km = models.FloatField(null=True)
    status = models.CharField(max_length=20, choices=ALERT_STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ['truck', 'weather_event']
        ordering = ['-severity', '-created_at']

    def __str__(self):
        return f"Alert: {self.truck.truck_id} | {self.weather_event.event_type} | Sev {self.severity}"


class NotificationLog(models.Model):
    CHANNEL_CHOICES = [('sms', 'SMS'), ('push', 'Push'), ('email', 'Email'), ('dashboard', 'Dashboard')]
    STATUS_CHOICES = [('sent', 'Sent'), ('delivered', 'Delivered'), ('failed', 'Failed'), ('retrying', 'Retrying')]
    alert = models.ForeignKey(TruckWeatherAlert, on_delete=models.CASCADE, related_name='notification_logs')
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES)
    recipient = models.CharField(max_length=100)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    provider_message_id = models.CharField(max_length=100, blank=True)
    error_message = models.TextField(blank=True)
    attempt_number = models.IntegerField(default=1)
    sent_at = models.DateTimeField(default=timezone.now)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-sent_at']


class WeatherCache(models.Model):
    grid_lat = models.DecimalField(max_digits=5, decimal_places=1)
    grid_lng = models.DecimalField(max_digits=5, decimal_places=1)
    weather_data = models.JSONField()
    alerts_data = models.JSONField(default=list)
    fetched_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    class Meta:
        unique_together = ['grid_lat', 'grid_lng']

    def is_fresh(self):
        return timezone.now() < self.expires_at


class AlertRule(models.Model):
    CONDITION_TYPE_CHOICES = [
        ('wind_speed', 'Wind Speed (km/h)'),
        ('visibility', 'Visibility (meters)'),
        ('rain_intensity', 'Rain Intensity (mm/h)'),
        ('snow_intensity', 'Snow Intensity (mm/h)'),
        ('temperature', 'Temperature (Celsius)'),
        ('weather_event_type', 'Specific Weather Event Type'),
    ]
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    condition_type = models.CharField(max_length=30, choices=CONDITION_TYPE_CHOICES)
    threshold_warning = models.FloatField(null=True, blank=True)
    threshold_critical = models.FloatField(null=True, blank=True)
    threshold_comparison = models.CharField(max_length=10,
        choices=[('gt', 'Greater Than'), ('lt', 'Less Than')], default='gt')
    weather_event_type = models.CharField(max_length=30, blank=True)
    applies_to_all_trucks = models.BooleanField(default=True)
    applies_to_hazmat_only = models.BooleanField(default=False)
    truck_type_filter = models.ManyToManyField('fleet_management.TruckType', blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Rule: {self.name} ({self.condition_type})"
