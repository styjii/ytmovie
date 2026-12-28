"""Rate limiting of costly operations (an analysis queries an external site)."""

from django.conf import settings
from rest_framework.throttling import UserRateThrottle


class AnalysisThrottle(UserRateThrottle):
    scope = "analyze"

    def get_rate(self) -> str:
        return f"{settings.YTMOVIE_ANALYZE_MAX_PER_MINUTE}/min"
