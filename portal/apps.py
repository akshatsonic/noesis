from django.apps import AppConfig


class PortalConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'portal'

    def ready(self):
        from . import signals  # noqa: F401 - registers tenant-upload cleanup
        from .connectors.api import registry
        from .connectors.release_bulletin import ReleaseBulletinConnector
        from .connectors.github import GitHubConnector

        if not registry.contains('release-bulletin', load=False):
            registry.register(ReleaseBulletinConnector())

        if not registry.contains('github', load=False):
            registry.register(GitHubConnector())
