"""
REST API Views for Weather Alert System
"""
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet_management.models import Truck
from weather_alerts.models import TruckWeatherAlert, AlertRule
from weather_alerts.tasks import update_truck_location, poll_weather_for_all_active_trucks
from .serializers import (
    TruckSerializer, TruckWeatherAlertSerializer,
    AlertRuleSerializer, LocationUpdateSerializer
)


class TruckLocationUpdateView(APIView):
    """POST /api/trucks/{truck_id}/location/ - GPS ingest from truck onboard unit."""
    permission_classes = [IsAuthenticated]

    def post(self, request, truck_id):
        try:
            truck = Truck.objects.get(truck_id=truck_id)
        except Truck.DoesNotExist:
            return Response({'error': 'Truck not found'}, status=status.HTTP_404_NOT_FOUND)

        serializer = LocationUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        update_truck_location.delay(
            truck_id=truck.id, latitude=data['latitude'], longitude=data['longitude'],
            speed_kmh=data.get('speed_kmh'), heading=data.get('heading_degrees'),
        )
        return Response({'status': 'location_updated', 'truck_id': truck_id,
                          'timestamp': timezone.now().isoformat()})


class TruckAlertListView(generics.ListAPIView):
    """GET /api/trucks/{truck_id}/alerts/ - Alerts for a specific truck."""
    serializer_class = TruckWeatherAlertSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return TruckWeatherAlert.objects.filter(
            truck__truck_id=self.kwargs['truck_id']
        ).select_related('weather_event').order_by('-created_at')[:50]


class AlertListView(generics.ListAPIView):
    """GET /api/alerts/ - All recent alerts with filters."""
    serializer_class = TruckWeatherAlertSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = TruckWeatherAlert.objects.select_related(
            'truck', 'operator__user', 'weather_event'
        ).order_by('-created_at')
        severity = self.request.query_params.get('severity')
        if severity:
            qs = qs.filter(severity__gte=int(severity))
        alert_status = self.request.query_params.get('status')
        if alert_status:
            qs = qs.filter(status=alert_status)
        if self.request.query_params.get('critical') == 'true':
            qs = qs.filter(is_critical=True)
        return qs[:100]


class AlertAcknowledgeView(APIView):
    """POST /api/alerts/{alert_id}/acknowledge/ - Driver acknowledges alert."""
    permission_classes = [IsAuthenticated]

    def post(self, request, alert_id):
        try:
            alert = TruckWeatherAlert.objects.get(id=alert_id)
        except TruckWeatherAlert.DoesNotExist:
            return Response({'error': 'Alert not found'}, status=status.HTTP_404_NOT_FOUND)
        if alert.status not in ('sent', 'pending'):
            return Response({'error': f'Alert is already {alert.status}'}, status=status.HTTP_400_BAD_REQUEST)
        alert.status = 'acknowledged'
        alert.acknowledged_at = timezone.now()
        alert.save(update_fields=['status', 'acknowledged_at'])
        return Response({'status': 'acknowledged', 'alert_id': alert_id,
                          'acknowledged_at': alert.acknowledged_at.isoformat()})


class FleetDashboardView(APIView):
    """GET /api/dashboard/ - Fleet manager summary."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.db.models import Count
        active_trucks = Truck.objects.filter(status='active').count()
        total_trucks = Truck.objects.exclude(status='decommissioned').count()
        active_alerts = TruckWeatherAlert.objects.filter(status__in=['pending', 'sent', 'acknowledged'])
        severity_counts = (
            active_alerts.values('severity').annotate(count=Count('id')).order_by('severity')
        )
        trucks_with_alerts = active_alerts.values('truck__truck_id').distinct().count()
        recent_critical = active_alerts.filter(is_critical=True).select_related(
            'truck', 'weather_event'
        ).order_by('-created_at')[:5]
        return Response({
            'fleet_summary': {
                'total_trucks': total_trucks,
                'active_trucks': active_trucks,
                'trucks_with_active_alerts': trucks_with_alerts,
            },
            'alert_summary': {
                'total_active_alerts': active_alerts.count(),
                'critical_alerts': active_alerts.filter(is_critical=True).count(),
                'by_severity': {str(r['severity']): r['count'] for r in severity_counts},
            },
            'recent_critical_alerts': TruckWeatherAlertSerializer(recent_critical, many=True).data,
        })


class AlertRuleListCreateView(generics.ListCreateAPIView):
    """GET/POST /api/rules/ - Manage alert rules."""
    serializer_class = AlertRuleSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return AlertRule.objects.filter(is_active=True).order_by('name')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class AlertRuleDetailView(generics.RetrieveUpdateDestroyAPIView):
    """GET/PUT/DELETE /api/rules/{id}/"""
    serializer_class = AlertRuleSerializer
    permission_classes = [IsAuthenticated]
    queryset = AlertRule.objects.all()

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active'])


class TruckListView(generics.ListAPIView):
    """GET /api/trucks/ - List all fleet trucks."""
    serializer_class = TruckSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        qs = Truck.objects.select_related(
            'current_operator__user', 'truck_type', 'fleet_manager__user'
        ).exclude(status='decommissioned')
        status_filter = self.request.query_params.get('status')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs.order_by('truck_id')


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def trigger_manual_weather_check(request):
    """POST /api/weather/check/ - Manually trigger weather poll."""
    task = poll_weather_for_all_active_trucks.delay()
    return Response({'status': 'check_triggered', 'task_id': task.id})
