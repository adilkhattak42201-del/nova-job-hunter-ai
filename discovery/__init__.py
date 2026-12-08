"""Discovery package (Milestone 3).

Discover job postings from **authorized sources** - public job-board APIs and
RSS feeds - plus the existing Gmail job-alert pipeline. No scraping of LinkedIn
or Indeed, and no automated "Easy Apply".
"""

from discovery.base import (
    DiscoveryError,
    DiscoveryQuery,
    JobPosting,
    JobProvider,
    ProviderResult,
    posting_matches,
)
from discovery.service import (
    DiscoveryService,
    DiscoverySummary,
    build_default_providers,
    create_default_discovery_service,
)

__all__ = [
    "DiscoveryError",
    "DiscoveryQuery",
    "JobPosting",
    "JobProvider",
    "ProviderResult",
    "posting_matches",
    "DiscoveryService",
    "DiscoverySummary",
    "build_default_providers",
    "create_default_discovery_service",
]
