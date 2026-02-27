"""
Fleet Management Models
Handles trucks, operators, routes, and maintenance records.
"""
from django.db import models
from django.contrib.auth.models import User
from django.core.validators import RegexValidator


class Operator(models.Model):
    """
    A truck operator / driver.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='operator_profile')
    employee_id = models.CharField(max_length=20, unique=True)
    phone_number = models.CharField(
        max_length=15,
        validators=[RegexValidator(r'^\+?1?\d{9,15}$', 'Enter a valid phone number.')]
    )
    license_number = models.CharField(max_length=30, unique=True)
    license_expiry = models.DateField()
    is_active = models.BooleanField(default=True)
    preferred_notification_channel = models.CharField(
        max_length=20,
        choices=[
            ('sms', 'SMS'),
            ('push', 'Push Notification'),
            ('both', 'SMS + Push'),
        ],
        default='both'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.get_full_name()} ({self.employee_id})"

    class Meta:
        ordering = ['employee_id']


class FleetManager(models.Model):
    """
    Fleet manager responsible for overseeing multiple trucks/operators.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='fleet_manager_profile')
    department = models.CharField(max_length=100)
    phone_number = models.CharField(max_length=15)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.user.get_full_name()} - {self.department}"


class TruckType(models.Model):
    """
    Classification of truck types (18-wheeler, tanker, flatbed, etc.)
    Each type may have different alert thresholds due to aerodynamics/cargo.
    """
    name = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)
    # Wind speed thresholds specific to this truck type
    wind_speed_warning_override_kmh = models.FloatField(null=True, blank=True,
        help_text="Override global wind warning threshold for this truck type")
    wind_speed_critical_override_kmh = models.FloatField(null=True, blank=True,
        help_text="Override global wind critical threshold for this truck type")
    # Flatbed trucks with hazmat cargo may need stricter thresholds
    requires_strict_alerts = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class Truck(models.Model):
    """
    A truck in the fleet. Tracks location, status, assigned operator.
    """
    STATUS_CHOICES = [
        ('active', 'Active - On Road'),
        ('idle', 'Idle - At Depot'),
        ('maintenance', 'Under Maintenance'),
        ('decommissioned', 'Decommissioned'),
    ]

    truck_id = models.CharField(max_length=20, unique=True)
    license_plate = models.CharField(max_length=20, unique=True)
    truck_type = models.ForeignKey(TruckType, on_delete=models.PROTECT, related_name='trucks')
    fleet_manager = models.ForeignKey(FleetManager, on_delete=models.SET_NULL, null=True,
                                       related_name='managed_trucks')
    current_operator = models.ForeignKey(Operator, on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='assigned_truck')

    # Current telemetry (updated via GPS feed)
    current_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    current_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_location_update = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='idle')
    year = models.IntegerField()
    make = models.CharField(max_length=50)
    model = models.CharField(max_length=50)
    vin = models.CharField(max_length=17, unique=True)

    # Alert preferences per truck (can override defaults)
    alert_radius_km = models.FloatField(default=50.0,
        help_text="Radius around truck's current location to check for weather events")
    receive_advisory_alerts = models.BooleanField(default=True,
        help_text="Receive non-critical advisory alerts")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.truck_id} - {self.make} {self.model} ({self.license_plate})"

    @property
    def has_valid_location(self):
        return self.current_latitude is not None and self.current_longitude is not None

    class Meta:
        ordering = ['truck_id']


class TruckLocationHistory(models.Model):
    """
    Historical GPS log for trucks. Used for route analysis and audit trails.
    """
    truck = models.ForeignKey(Truck, on_delete=models.CASCADE, related_name='location_history')
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    speed_kmh = models.FloatField(null=True, blank=True)
    heading_degrees = models.FloatField(null=True, blank=True)
    recorded_at = models.DateTimeField()

    class Meta:
        ordering = ['-recorded_at']
        indexes = [
            models.Index(fields=['truck', '-recorded_at']),
        ]


class MaintenanceRecord(models.Model):
    """
    Maintenance history for a truck. Relevant for understanding if a truck
    should receive stricter alerts (e.g., aging brakes + icy roads = more caution).
    """
    MAINTENANCE_TYPE_CHOICES = [
        ('routine', 'Routine Service'),
        ('brake', 'Brake Service'),
        ('tire', 'Tire Replacement'),
        ('engine', 'Engine Repair'),
        ('suspension', 'Suspension Work'),
        ('electrical', 'Electrical System'),
        ('emergency', 'Emergency Repair'),
        ('inspection', 'Safety Inspection'),
    ]

    truck = models.ForeignKey(Truck, on_delete=models.CASCADE, related_name='maintenance_records')
    maintenance_type = models.CharField(max_length=20, choices=MAINTENANCE_TYPE_CHOICES)
    description = models.TextField()
    performed_by = models.CharField(max_length=100)
    performed_at = models.DateTimeField()
    next_service_due = models.DateTimeField(null=True, blank=True)
    mileage_at_service = models.IntegerField(null=True, blank=True)
    cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Flag if truck has safety-critical components recently serviced
    safety_critical = models.BooleanField(default=False,
        help_text="Was this maintenance safety-critical (brakes, tires, suspension)?")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.truck.truck_id} - {self.get_maintenance_type_display()} on {self.performed_at.date()}"

    class Meta:
        ordering = ['-performed_at']


class Route(models.Model):
    """
    A planned or active delivery route for a truck.
    """
    STATUS_CHOICES = [
        ('planned', 'Planned'),
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('diverted', 'Diverted'),
    ]

    truck = models.ForeignKey(Truck, on_delete=models.CASCADE, related_name='routes')
    operator = models.ForeignKey(Operator, on_delete=models.SET_NULL, null=True, related_name='routes')
    route_name = models.CharField(max_length=100)
    origin_name = models.CharField(max_length=100)
    origin_latitude = models.DecimalField(max_digits=9, decimal_places=6)
    origin_longitude = models.DecimalField(max_digits=9, decimal_places=6)
    destination_name = models.CharField(max_length=100)
    destination_latitude = models.DecimalField(max_digits=9, decimal_places=6)
    destination_longitude = models.DecimalField(max_digits=9, decimal_places=6)
    estimated_departure = models.DateTimeField()
    estimated_arrival = models.DateTimeField()
    actual_departure = models.DateTimeField(null=True, blank=True)
    actual_arrival = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='planned')
    cargo_description = models.TextField(blank=True)
    is_hazmat = models.BooleanField(default=False,
        help_text="Does this route carry hazardous materials? Triggers stricter alerts.")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.route_name}: {self.origin_name} → {self.destination_name}"

    class Meta:
        ordering = ['-estimated_departure']


class RouteWaypoint(models.Model):
    """
    Individual waypoints/stops along a route.
    """
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name='waypoints')
    sequence = models.IntegerField()
    location_name = models.CharField(max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    estimated_arrival = models.DateTimeField(null=True, blank=True)
    actual_arrival = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['sequence']
        unique_together = ['route', 'sequence']
