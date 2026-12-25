from django.apps import AppConfig


class DownloaderConfig(AppConfig):
    name = "downloader"
    verbose_name = "YTMovie"

    def ready(self) -> None:
        from . import checks  # noqa: F401  (enregistre les vérifications système)
