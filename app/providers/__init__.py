"""Provider registry."""
from __future__ import annotations

from app.providers.base import Hit, Provider  # noqa: F401
from app.providers.community import (  # noqa: F401
    BilibiliProvider,
    CsdnProvider,
    HackerNewsProvider,
    JuejinProvider,
    StackOverflowProvider,
)
from app.providers.forums import (  # noqa: F401
    ChinadslProvider,
    PojieProvider,
    RightProvider,
    ZndsProvider,
)
from app.providers.github import GithubProvider  # noqa: F401
from app.providers.media import CnWebProvider, MediaProvider  # noqa: F401
from app.providers.packages import (  # noqa: F401
    DockerHubProvider,
    HuggingFaceProvider,
    NpmProvider,
    PyPiProvider,
)
from app.providers.websearch import BingProvider  # noqa: F401

ALL_PROVIDERS = [
    GithubProvider(),
    NpmProvider(),
    PyPiProvider(),
    DockerHubProvider(),
    HuggingFaceProvider(),
    JuejinProvider(),
    CsdnProvider(),
    BilibiliProvider(),
    StackOverflowProvider(),
    HackerNewsProvider(),
    RightProvider(),
    PojieProvider(),
    ChinadslProvider(),
    ZndsProvider(),
    BingProvider(),
    MediaProvider(),
    CnWebProvider(),
]

PROVIDERS = {p.id: p for p in ALL_PROVIDERS}
DEFAULT_SOURCES = [p.id for p in ALL_PROVIDERS]


def provider_meta() -> list:
    return [
        {
            "id": p.id,
            "label": p.label,
            "category": p.category,
            "weight": p.weight,
            "supports": list(p.supports),
        }
        for p in ALL_PROVIDERS
    ]
