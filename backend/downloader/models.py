import uuid
from typing import TYPE_CHECKING

from django.conf import settings
from django.db import models

# Longueur maximale d'un identifiant de vidéo : 11 caractères pour YouTube, jusqu'à ~25 chiffres
# (ou « pfbid… » pour une publication) pour Facebook.
VIDEO_ID_MAX_LENGTH = 64
PLATFORM_MAX_LENGTH = 20


def owner_field(related_name: str) -> models.ForeignKey:
    """Compte propriétaire. Nul seulement pour les données créées avant l'authentification : elles ne'
    sont visibles de personne tant qu'elles ne sont pas rattachées (`manage.py claim_legacy_data`)."""
    return models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name=related_name
    )


class UserFolder(models.Model):
    """Sous-dossier de téléchargement d'un compte (voir `services.files`)."""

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
    """Résultat d'une analyse (extract_info, sans téléchargement).

    Il sert de référence au moment de confirmer : les options choisies sont
    revérifiées côté serveur contre ce qui existe réellement pour la vidéo.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = owner_field("video_analyses")
    owner_id: int | None  # colonne de la clé étrangère (annotation de type seulement)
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
    """Un téléchargement : ses options, sa progression, son résultat."""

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

    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    phase = models.CharField(max_length=20, blank=True)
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

    if TYPE_CHECKING:  # généré par Django à partir des `choices` ; déclaré ici pour le vérificateur de types
        def get_status_display(self) -> str: ...

    def __str__(self) -> str:
        return f"{self.title or self.video_id} [{self.get_status_display()}]"

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE_STATUSES


class WaitingItem(models.Model):
    """Une vidéo mise de côté dans la liste d'attente, à télécharger plus tard.

    L'élément garde ce qu'il faut pour lancer le téléchargement sans nouvelle analyse (URL,
    options déjà validées contre l'analyse d'origine) et ce qu'il faut pour l'afficher (fiche de
    la vidéo, résumé lisible des options). Il ne contient aucun lien de flux signé : ceux-ci
    expirent, et le téléchargement refait de lui-même l'extraction au moment voulu.

    Au lancement, l'élément reçoit sa `job` : c'est un `DownloadJob` ordinaire, suivi et annulé
    par le système de téléchargement existant. L'élément n'est qu'un pense-bête devant lui.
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
        null=True, blank=True,
        help_text="Analyse de la vidéo à l'ajout (formats, langues, sous-titres proposés) : elle sert à valider et à "
        "modifier les options. Vide pour les éléments ajoutés avant cette fonction : relue à la première modification.",
    )
    job = models.ForeignKey(
        DownloadJob, null=True, blank=True, on_delete=models.SET_NULL, related_name="waiting_items",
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
    """Réglages des cookies YouTube et Facebook (une seule ligne). Aucun cookie n'est stocké ici :
    le fichier importé est chiffré sur disque (cookie_store), la base ne garde que sa description."""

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
    imported_summary = models.JSONField(default=dict, blank=True)  # description sans valeurs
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
    """Jeton d'import pour une extension de navigateur ou un agent local. Seule l'empreinte
    SHA-256 est conservée : le jeton lui-même n'est montré qu'une fois, à sa création."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=60)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
