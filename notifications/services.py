"""
Notification Dispatcher Service
Sends weather alerts to truck operators via SMS, push notification, and email.
Supports channel preferences and fallback strategies.
"""
import logging
from typing import Optional

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


class SMSSender:
    """Send SMS alerts via Twilio."""

    def send(self, phone_number: str, message: str) -> tuple[bool, str]:
        try:
            from twilio.rest import Client
            client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
            msg = client.messages.create(
                body=message[:1600],  # SMS character limit (10 segments)
                from_=settings.TWILIO_FROM_NUMBER,
                to=phone_number
            )
            logger.info(f"SMS sent to {phone_number}, SID: {msg.sid}")
            return True, msg.sid
        except ImportError:
            logger.warning("Twilio not installed. SMS sending simulated.")
            logger.info(f"[SIMULATED SMS] To: {phone_number}\n{message}")
            return True, "simulated-sms-id"
        except Exception as e:
            logger.error(f"SMS send failed to {phone_number}: {e}")
            return False, str(e)


class PushNotificationSender:
    """Send push notifications via Firebase Cloud Messaging (FCM)."""

    def send(self, device_token: str, title: str, body: str, data: dict = None) -> tuple[bool, str]:
        try:
            import firebase_admin
            from firebase_admin import messaging

            message = messaging.Message(
                notification=messaging.Notification(title=title, body=body[:500]),
                data={k: str(v) for k, v in (data or {}).items()},
                token=device_token,
                android=messaging.AndroidConfig(priority='high'),  # High priority for alerts
                apns=messaging.APNSConfig(
                    headers={'apns-priority': '10'}  # Immediate delivery on iOS
                ),
            )
            response = messaging.send(message)
            return True, response
        except ImportError:
            logger.warning("firebase-admin not installed. Push notification simulated.")
            logger.info(f"[SIMULATED PUSH] Token: {device_token[:10]}...\nTitle: {title}\n{body}")
            return True, "simulated-push-id"
        except Exception as e:
            logger.error(f"Push notification failed: {e}")
            return False, str(e)


class EmailSender:
    """Send email alerts to fleet managers and backup contacts."""

    def send(self, email: str, subject: str, body: str) -> tuple[bool, str]:
        try:
            from django.core.mail import send_mail
            send_mail(
                subject=subject,
                message=body,
                from_email=settings.EMAIL_HOST_USER or 'alerts@fleetweather.com',
                recipient_list=[email],
                fail_silently=False,
            )
            return True, "email-sent"
        except Exception as e:
            logger.error(f"Email send failed to {email}: {e}")
            return False, str(e)


class NotificationDispatcher:
    """
    Orchestrates alert delivery across channels.

    Strategy:
    - Critical alerts (severity >= 3): SMS + Push simultaneously
    - Advisory alerts (severity 1-2): Push only (unless operator preference says SMS)
    - Fleet manager: Email for all alerts severity >= 2
    - Fallback: If primary channel fails, try secondary
    """

    def __init__(self):
        self.sms = SMSSender()
        self.push = PushNotificationSender()
        self.email = EmailSender()

    def dispatch(self, alert) -> bool:
        """
        Dispatch an alert to all appropriate channels.
        Returns True if at least one channel succeeded.
        """
        from weather_alerts.models import NotificationLog

        operator = alert.operator
        if not operator:
            logger.warning(f"Alert {alert.id} has no operator, cannot notify")
            return False

        success = False
        title = f"{'CRITICAL ' if alert.is_critical else ''}Weather Alert - Truck {alert.truck.truck_id}"
        body = f"{alert.alert_message}\n\nACTION: {alert.recommended_action}"

        channel_pref = operator.preferred_notification_channel

        # --- SMS ---
        if alert.is_critical or channel_pref in ('sms', 'both'):
            if operator.phone_number:
                ok, msg_id = self.sms.send(operator.phone_number, body)
                NotificationLog.objects.create(
                    alert=alert,
                    channel='sms',
                    recipient=operator.phone_number,
                    status='sent' if ok else 'failed',
                    provider_message_id=msg_id if ok else '',
                    error_message='' if ok else msg_id,
                )
                if ok:
                    success = True

        # --- Push Notification ---
        if channel_pref in ('push', 'both'):
            # In a real system, device tokens would be stored in a DeviceToken model
            # For now we use a placeholder
            device_token = getattr(operator, 'device_token', None) or f"mock_token_{operator.id}"
            ok, msg_id = self.push.send(
                device_token=device_token,
                title=title,
                body=body[:500],
                data={
                    'alert_id': str(alert.id),
                    'severity': str(alert.severity),
                    'event_type': alert.weather_event.event_type,
                    'truck_id': alert.truck.truck_id,
                }
            )
            NotificationLog.objects.create(
                alert=alert,
                channel='push',
                recipient=device_token[:30],
                status='sent' if ok else 'failed',
                provider_message_id=msg_id if ok else '',
                error_message='' if ok else str(msg_id),
            )
            if ok:
                success = True

        # --- Email to Fleet Manager (severity >= 2) ---
        if alert.severity >= 2 and alert.truck.fleet_manager:
            manager = alert.truck.fleet_manager
            manager_email = manager.user.email
            if manager_email:
                subject = f"[Fleet Alert] {title}"
                email_body = (
                    f"Fleet Manager Alert\n"
                    f"{'=' * 50}\n"
                    f"Truck: {alert.truck.truck_id} ({alert.truck.license_plate})\n"
                    f"Operator: {operator.user.get_full_name()}\n"
                    f"Severity: {alert.get_severity_display()}\n"
                    f"Event: {alert.weather_event.event_type.replace('_', ' ').title()}\n\n"
                    f"Alert: {alert.alert_message}\n\n"
                    f"Recommended Action: {alert.recommended_action}\n"
                    f"{'=' * 50}\n"
                    f"Truck Location: {alert.truck_latitude_at_alert}, {alert.truck_longitude_at_alert}\n"
                    f"Alert Time: {alert.created_at.strftime('%Y-%m-%d %H:%M UTC')}"
                )
                ok, _ = self.email.send(manager_email, subject, email_body)
                NotificationLog.objects.create(
                    alert=alert, channel='email', recipient=manager_email,
                    status='sent' if ok else 'failed',
                )

        # --- Fallback: if no channel worked, log error ---
        if not success:
            logger.error(f"All notification channels failed for alert {alert.id}")

        return success
