import uuid

from django.db import models


class VideoAnalysis(models.Model):
    """Résultat d'une analyse (extract_info, sans téléchargement).

    Il sert de référence au moment de confirmer : les options choisies sont
    revérifiées côté serveur contre ce qui existe réellement pour la vidéo.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    video_id = models.CharField(max_length=11, db_index=True)
    url = models.URLField(max_length=300, help_text="URL canonique transmise à yt-dlp.")
    title = models.CharField(max_length=300, blank=True)
    data = models.JSONField(help_text="Vidéo et options réellement disponibles.")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "analyse"

    def __str__(self) -> str:
        return f"{self.title or self.video_id} ({self.created_at:%Y-%m-%d %H:%M})"


class DownloadJob(models.Model):
    """Un téléchargement : ses options, sa progression, son résultat."""

    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        RUNNING = "running", "En cours"
        DONE = "done", "Terminé"
        FAILED = "failed", "Échec"
        CANCELLED = "cancelled", "Annulé"

    ACTIVE_STATUSES = (Status.PENDING, Status.RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    video_id = models.CharField(max_length=11, db_index=True)
    url = models.URLField(max_length=300)
    title = models.CharField(max_length=300, blank=True)
    channel = models.CharField(max_length=200, blank=True)
    thumbnail = models.URLField(max_length=300, blank=True)
    duration = models.PositiveIntegerField(null=True, blank=True, help_text="Secondes.")

    options = models.JSONField(default=dict)

    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    phase = models.CharField(max_length=20, blank=True)
    progress = models.FloatField(default=0, help_text="Pourcentage, de 0 à 100.")
    downloaded_bytes = models.BigIntegerField(default=0)
    total_bytes = models.BigIntegerField(null=True, blank=True)
    speed = models.FloatField(null=True, blank=True, help_text="Octets par seconde.")
    eta = models.PositiveIntegerField(null=True, blank=True, help_text="Secondes.")

    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.TextField(blank=True)
    error_detail = models.TextField(blank=True, help_text="Texte technique d'origine de l'erreur.")
    retryable = models.BooleanField(default=False)
    warnings = models.JSONField(
        default=list, blank=True, help_text="Avertissements d'un téléchargement terminé."
    )

    files = models.JSONField(default=list, blank=True)
    attempts = models.PositiveSmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "téléchargement"

    def __str__(self) -> str:
        return f"{self.title or self.video_id} [{self.get_status_display()}]"

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE_STATUSES
