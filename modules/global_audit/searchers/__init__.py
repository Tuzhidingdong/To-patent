"""Global patent search adapters and concurrent coordinator."""

from .base import AdapterResponse, PatentSearchQuery, SearchAdapter, SearchCoordinator
from .cnipa import CNIPAAdapter
from .epo_ops import EPOOPSAdapter
from .google_patents import GooglePatentsAdapter
from .patentsview import PatentsViewAdapter
from .portal_stubs import JPlatPatAdapter, KIPRISAdapter
from .wipo import WIPOPatentscopeAdapter


def build_default_adapters(*, browser_search=False, browser_config=None):
    """Build provider adapters; browser portals replace their HTTP-only peers."""
    if browser_search:
        from .browser_search import build_browser_adapters

        browser_adapters = build_browser_adapters(browser_config)
        retained = [EPOOPSAdapter(), PatentsViewAdapter(), JPlatPatAdapter(), KIPRISAdapter()]
        return [*browser_adapters, *retained]
    return [
        CNIPAAdapter(), GooglePatentsAdapter(), WIPOPatentscopeAdapter(),
        EPOOPSAdapter(), PatentsViewAdapter(), JPlatPatAdapter(), KIPRISAdapter(),
    ]


__all__ = [
    "AdapterResponse", "PatentSearchQuery", "SearchAdapter", "SearchCoordinator",
    "CNIPAAdapter", "EPOOPSAdapter", "GooglePatentsAdapter", "PatentsViewAdapter",
    "JPlatPatAdapter", "KIPRISAdapter", "WIPOPatentscopeAdapter",
    "build_default_adapters",
]
