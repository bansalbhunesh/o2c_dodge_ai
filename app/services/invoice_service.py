"""
app/services/invoice_service.py
================================
Thin service layer between the invoice routes and the graph query.
"""

import time
from typing import Optional

import networkx as nx

from app.core.config import settings
from queries import OpenInvoice, get_open_invoices

_cache: Optional[list[OpenInvoice]] = None
_cache_ts: float = 0.0



def get_open_invoices_cached(G: nx.DiGraph) -> tuple[list[OpenInvoice], bool]:
    """Return (invoices, cache_hit)."""
    global _cache, _cache_ts

    ttl = settings.INVOICE_CACHE_TTL_SECONDS
    now = time.monotonic()

    if _cache is not None and ttl > 0 and (now - _cache_ts) < ttl:
        return _cache, True

    result = get_open_invoices(G)
    _cache = result
    _cache_ts = now
    return result, False



def invalidate_invoice_cache() -> None:
    global _cache, _cache_ts
    _cache = None
    _cache_ts = 0.0
