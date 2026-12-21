"""Rattache à un compte les téléchargements et la liste d'attente créés avant l'authentification."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from downloader.models import DownloadJob, WaitingItem


class Command(BaseCommand):
    help = (
        "Rattache au compte indiqué les téléchargements et éléments de la liste d'attente sans propriétaire "
        "(créés avant l'ajout des comptes). Sans cela, personne ne les voit."
    )

    def add_arguments(self, parser):
        parser.add_argument("username", help="identifiant du compte qui reçoit ces données")

    @transaction.atomic
    def handle(self, *args, username, **options):
        User = get_user_model()
        try:
            owner = User.objects.get(**{User.USERNAME_FIELD: username})
        except User.DoesNotExist:
            raise CommandError(f"Compte introuvable : {username!r}.") from None

        # Les rangs sont propres à chaque liste : les anciens éléments passent après ceux du compte.
        last = max(WaitingItem.objects.filter(owner=owner).values_list("position", flat=True), default=-1)
        orphans = list(WaitingItem.objects.filter(owner__isnull=True).order_by("position", "created_at"))
        for rank, item in enumerate(orphans, start=last + 1):
            item.owner, item.position = owner, rank
            item.save(update_fields=["owner", "position"])
        jobs = DownloadJob.objects.filter(owner__isnull=True).update(owner=owner)
        self.stdout.write(
            self.style.SUCCESS(
                f"Rattaché à « {owner} » : {len(orphans)} élément(s) de la liste d'attente, {jobs} téléchargement(s)."
            )
        )
