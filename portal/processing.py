"""The mandatory outbound boundary for future model clients.

Ingestion code must call this function before invoking a model sender. Approval
is tied to both the tenant and the exact configured destination URL.
"""

from django.conf import settings

from .models import DestinationApproval


class ProcessingNotApproved(PermissionError):
    pass


def send_source_content(tenant, kind, content, url, sender):
    destination = settings.NOESIS_PROCESSING_DESTINATIONS.get(kind)
    if (
        destination is None
        or destination[1] != url
        or not DestinationApproval.objects.filter(tenant=tenant, kind=kind, url=url).exists()
    ):
        raise ProcessingNotApproved(f'{kind} processing is not approved for this tenant and destination')
    return sender(url, content)
