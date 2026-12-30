import uuid
from typing import TYPE_CHECKING

from django.conf import settings
from django.db import models

# Maximum length of a video identifier: 11 characters for YouTube, up to about 25 digits
# (or "pfbid..." for a post) for Facebook.
VIDEO_ID_MAX_LENGTH = 64
PLATFORM_MAX_LENGTH = 20


def owner_field(related_name: str) -> models.ForeignKey:
    """Owning account. Null only for data created before authentication: nobody can see it until it is
    assigned (`manage.py claim_legacy_data`).
    """
    return models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name=related_name
    )


class UserFolder(models.Model):
    """Download subfolder of an account (see `services.files`)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="download_folder"
    )
    name = models.CharField(max_length=120)
    key = models.CharField(max_length=360, unique=True, help_text="Nom sans distinction de casse.")

    class Meta:
        verbose_name = "dossier de compte"

    def __str__(self) -> str:
        return self.name


class VideoAnalysis(models.Model):
    """Result of an analysis (extract_info, without download).

    It is the reference at confirmation time: the chosen options are checked again server-side against
    what actually exists for the video.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = owner_field("video_analyses")
    owner_id: int | None  # foreign key column (type annotation only)
    platform = models.CharField(max_length=PLATFORM_MAX_LENGTH, default="youtube", db_index=True)
    video_id = models.CharField(max_length=VIDEO_ID_MAX_LENGTH, db_index=True)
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
    """A download: its options, progress and result."""

    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        RUNNING = "running", "En cours"
        DONE = "done", "Terminé"
        FAILED = "failed", "Échec"
        CANCELLED = "cancelled", "Annulé"

    ACTIVE_STATUSES = (Status.PENDING, Status.RUNNING)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = owner_field("download_jobs")
    owner_id: int | None
    platform = models.CharField(max_length=PLATFORM_MAX_LENGTH, default="youtube", db_index=True)
    video_id = models.CharField(max_length=VIDEO_ID_MAX_LENGTH, db_index=True)
    url = models.URLField(max_length=300)
    title = models.CharField(max_length=300, blank=True)
    channel = models.CharField(max_length=200, blank=True)
    thumbnail = models.URLField(max_length=300, blank=True)
    duration = models.PositiveIntegerField(null=True, blank=True, help_text="Secondes.")

    options = models.JSONField(default=dict)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    phase = models.CharField(max_length=20, blank=True)
    steps = models.JSONField(default=list, blank=True, help_text="Historique des étapes (voir services.steps).")
    progress = models.FloatField(default=0, help_text="Pourcentage, de 0 à 100.")
    downloaded_bytes = models.BigIntegerField(default=0)
    total_bytes = models.BigIntegerField(null=True, blank=True)
    total_estimated = models.BooleanField(
        default=False, help_text="La taille totale est une estimation (flux fragmenté, taille annoncée approximative)."
    )
    speed = models.FloatField(null=True, blank=True, help_text="Octets par seconde.")
    eta = models.PositiveIntegerField(null=True, blank=True, help_text="Secondes.")

    error_code = models.CharField(max_length=40, blank=True)
    error_message = models.TextField(blank=True)
    error_detail = models.TextField(blank=True, help_text="Texte technique d'origine de l'erreur.")
    retryable = models.BooleanField(default=False)
    warnings = models.JSONField(default=list, blank=True, help_text="Avertissements d'un téléchargement terminé.")

    files = models.JSONField(default=list, blank=True)
    attempts = models.PositiveSmallIntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("use_downloader", "Peut télécharger des vidéos")]
        verbose_name = "téléchargement"

    if TYPE_CHECKING:  # generated by Django from `choices`; declared here for the type checker

        def get_status_display(self) -> str: ...

    def __str__(self) -> str:
        return f"{self.title or self.video_id} [{self.get_status_display()}]"

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE_STATUSES


class WaitingItem(models.Model):
    """A video set aside in the waiting list, to be downloaded later.

    The item keeps what is needed to start the download without a new analysis (URL, options already
    validated against the original analysis) and to display it (video details, readable summary of the
    options). It holds no signed stream link: those expire, and the download extracts again on its own.

    When started, the item gets its `job`: an ordinary `DownloadJob`, tracked and cancelled by the
    existing download system.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = owner_field("waiting_items")
    owner_id: int | None
    position = models.PositiveIntegerField(db_index=True, help_text="Rang dans la liste de ce compte (0 = premier).")
    platform = models.CharField(max_length=PLATFORM_MAX_LENGTH, default="youtube", db_index=True)
    video_id = models.CharField(max_length=VIDEO_ID_MAX_LENGTH, db_index=True)
    url = models.URLField(max_length=300, help_text="URL canonique transmise à yt-dlp.")
    title = models.CharField(max_length=300, blank=True)
    video = models.JSONField(default=dict, help_text="Fiche de la vidéo au moment de l'ajout.")
    options = models.JSONField(default=dict, help_text="Options validées (DownloadOptions).")
    summary = models.JSONField(default=dict, blank=True, help_text="Résumé lisible des options, pour l'affichage.")
    analysis = models.JSONField(
        null=True,
        blank=True,
        help_text="Analyse de la vidéo à l'ajout (formats, langues, sous-titres proposés) : elle sert à valider et à "
        "modifier les options. Vide pour les éléments ajoutés avant cette fonction : relue à la première modification.",
    )
    job = models.ForeignKey(
        DownloadJob,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="waiting_items",
        help_text="Téléchargement créé au lancement ; vide tant que la vidéo attend.",
    )
    job_id: uuid.UUID | None
    start_error = models.JSONField(
        default=dict, blank=True, help_text="Dernière raison pour laquelle le lancement a échoué (avant toute tâche)."
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "created_at"]
        verbose_name = "élément de la liste d'attente"
        verbose_name_plural = "liste d'attente"

    def __str__(self) -> str:
        return f"{self.title or self.video_id} (n° {self.position + 1})"


class CookieSettings(models.Model):
    """YouTube and Facebook cookie settings (a single row). No cookie is stored here: the imported file is
    encrypted on disk (cookie_store); the database keeps only its description.
    """

    class Mode(models.TextChoices):
        AUTO = "auto", "Automatique"
        BROWSER = "browser", "Navigateur choisi"
        FILE = "file", "Fichier importé"
        NONE = "none", "Aucun cookie"

    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.AUTO)
    browser = models.CharField(max_length=20, blank=True)
    profile = models.CharField(max_length=120, blank=True, help_text="Nom du dossier du profil.")
    imported_at = models.DateTimeField(null=True, blank=True)
    imported_via = models.CharField(max_length=80, blank=True)
    imported_summary = models.JSONField(default=dict, blank=True)  # description without values
    last_check = models.JSONField(default=dict, blank=True)
    last_error = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "réglages des cookies"
        verbose_name_plural = "réglages des cookies"
        permissions = [("manage_cookies", "Peut gérer les cookies YouTube")]

    @classmethod
    def load(cls) -> "CookieSettings":
        return cls.objects.get_or_create(pk=1)[0]


class CookieAgentToken(models.Model):
    """Import token for a browser extension or a local agent. Only the SHA-256 hash is kept: the token
    itself is shown once, when created.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=60)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
