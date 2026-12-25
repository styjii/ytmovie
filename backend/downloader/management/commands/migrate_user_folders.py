"""Déplace les anciens dossiers « u<id> » vers les dossiers nommés d'après les comptes."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from downloader.models import DownloadJob
from downloader.services import files


class Command(BaseCommand):
    help = (
        "Déplace les fichiers des anciens dossiers « u<id> » vers le dossier du compte et met à jour les "
        "téléchargements. Sans --apply, affiche seulement ce qui serait fait. Arrêtez le serveur avant."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="exécute réellement le déplacement")

    def handle(self, *args, apply, **options):
        root = files.download_root()
        for user in get_user_model().objects.order_by("pk"):
            legacy = files.legacy_dir_name(user.pk)
            old = root / legacy
            if old.is_symlink():
                self.stderr.write(f"{legacy} : lien symbolique, ignoré.")
                continue
            jobs = DownloadJob.objects.filter(owner=user)
            if jobs.filter(status__in=DownloadJob.ACTIVE_STATUSES).exists():
                self.stderr.write(f"{legacy} : téléchargement en cours, ignoré.")
                continue
            sources = sorted(p for p in old.iterdir()) if old.is_dir() else []
            referenced = any(e["name"].startswith(f"{legacy}/") for job in jobs for e in job.files or [])
            if not sources and not referenced:
                continue
            if not apply:
                # Aucune écriture, pas même l'attribution du nom de dossier.
                name = getattr(getattr(user, "download_folder", None), "name", None)
                name = name or files.safe_dir_name(user.get_username())
                self.stdout.write(f"{legacy} -> {name} : {len(sources)} élément(s)")
                continue
            new = files.destination_for(user.pk)
            new.mkdir(parents=True, exist_ok=True)
            moved = 0
            for path in sources:
                target = new / path.name
                if target.exists():
                    self.stderr.write(f"{legacy}/{path.name} : existe déjà dans {new.name}, laissé en place.")
                    continue
                path.rename(target)
                moved += 1
            self._update_jobs(jobs, legacy, new)
            if old.is_dir() and not any(old.iterdir()):
                old.rmdir()
            self.stdout.write(f"{legacy} -> {new.name} : {moved} élément(s) déplacé(s)")
        if not apply:
            self.stdout.write("Simulation : relancez avec --apply pour exécuter.")

    @transaction.atomic
    def _update_jobs(self, jobs, legacy, new):
        """Réécrit les chemins d'après ce qui est sur le disque : relancer la commande répare un arrêt brutal."""
        for job in jobs:
            entries, changed = job.files or [], False
            for entry in entries:
                top, _, rest = entry["name"].partition("/")
                if top == legacy and not (files.download_root() / entry["name"]).exists() and (new / rest).is_file():
                    entry["name"], changed = f"{new.name}/{rest}", True
            if changed:
                job.save(update_fields=["files"])
