"""Global patent search adapters and concurrent coordinator."""

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter, SearchCoordinator
from .cnipa import CNIPAAdapter
from .epo_ops import EPOOPSAdapter
from .google_patents import GooglePatentsAdapter
from .patentsview import PatentsViewAdapter
from .portal_stubs import JPlatPatAdapter, KIPRISAdapter
from .wipo import WIPOPatentscopeAdapter

def build_default_adapters():
    """Build provider adapters; credentials are read lazily from environment."""
    return [
        CNIPAAdapter(),
        GooglePatentsAdapter(),
        WIPOPatentscopeAdapter(),
        EPOOPSAdapter(),
        PatentsViewAdapter(),
        JPlatPatAdapter(),
        KIPRISAdapter(),
    ]

__all__ = [
    "AdapterResponse", "PatentSearchQuery", "SearchAdapter", "SearchCoordinator",
    "CNIPAAdapter", "EPOOPSAdapter", "GooglePatentsAdapter", "PatentsViewAdapter",
    "JPlatPatAdapter", "KIPRISAdapter", "WIPOPatentscopeAdapter",
    "build_default_adapters",
]
