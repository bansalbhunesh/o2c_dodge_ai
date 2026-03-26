"""
app/models/gaps.py
===================
Pydantic response models for the process gap report endpoint.
Mirrors ProcessGap and GapReport from queries.py.
"""

from typing import Optional
from pydantic import BaseModel
from queries import GapType


class ProcessGapItem(BaseModel):
    gap_type:    GapType
    node_id:     str
    node_type:   str
    amount:      Optional[float] = None
    currency:    str
    date:        str
    status_hint: str

    model_config = {"use_enum_values": True}


class GapReportResponse(BaseModel):
    total:       int
    no_delivery: list[ProcessGapItem]
    no_billing:  list[ProcessGapItem]
    no_journal:  list[ProcessGapItem]
