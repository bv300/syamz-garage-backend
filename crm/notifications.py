from django.utils import timezone

from crm.models import Notification


def notify_customer(*, recipient_id, event, title, message, resource_type="", resource_id=""):
    return Notification.objects.create(
        recipient_id=recipient_id,
        channel=Notification.Channel.IN_APP,
        event=event,
        status="delivered",
        title=title,
        message=message,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        sent_at=timezone.now(),
    )
