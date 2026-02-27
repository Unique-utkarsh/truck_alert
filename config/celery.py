"""Celery Application Configuration"""
import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery('weather_alert_system')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()

app.conf.task_routes = {
    'weather_alerts.tasks.dispatch_critical_alert': {'queue': 'critical'},
    'weather_alerts.tasks.check_severe_weather_alerts': {'queue': 'critical'},
    'weather_alerts.tasks.poll_weather_for_all_active_trucks': {'queue': 'default'},
    'weather_alerts.tasks.dispatch_non_critical_alert': {'queue': 'default'},
    'weather_alerts.tasks.update_truck_location': {'queue': 'default'},
    'weather_alerts.tasks.cleanup_old_alerts': {'queue': 'low'},
}


app.conf.worker_prefetch_multiplier = 1  
app.conf.task_acks_late = True          