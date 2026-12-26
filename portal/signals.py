"""Remove tenant-private upload bytes when their database row is deleted."""

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import UploadedDocument


@receiver(post_delete, sender=UploadedDocument)
def delete_uploaded_file(sender, instance, **kwargs):
    if instance.file and instance.file.name:
        storage, name = instance.file.storage, instance.file.name
        transaction.on_commit(lambda: storage.delete(name))
