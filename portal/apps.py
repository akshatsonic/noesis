from django.apps import AppConfig


class PortalConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'portal'

    def ready(self):
        from .connectors.api import registry
        from .connectors.release_bulletin import ReleaseBulletinConnector

        if not registry.contains('release-bulletin', load=False):
            registry.register(ReleaseBulletinConnector())
