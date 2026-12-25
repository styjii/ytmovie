"""Limitation de débit des opérations coûteuses (une analyse interroge un site externe)."""

from django.conf import settings
from rest_framework.throttling import UserRateThrottle


class AnalysisThrottle(UserRateThrottle):
    scope = "analyze"

    def get_rate(self) -> str:
        return f"{settings.YTMOVIE_ANALYZE_MAX_PER_MINUTE}/min"
