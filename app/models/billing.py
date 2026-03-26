"""
app/models/billing.py
======================
Pydantic response model for the billing-to-payment trace endpoint.
"""

from typing import Optional

from pydantic import BaseModel

from queries import PaymentStatus


class BillingTraceResponse(BaseModel):
    billing_doc_id: str
    status: PaymentStatus
    billing_amount: Optional[float] = None
    billing_currency: Optional[str] = None
    billing_date: Optional[str] = None
    company_code: Optional[str] = None
    journal_id: Optional[str] = None
    journal_posted_date: Optional[str] = None
    journal_amount: Optional[float] = None
    journal_gl_account: Optional[str] = None
    payment_id: Optional[str] = None
    payment_amount: Optional[float] = None
    payment_currency: Optional[str] = None
    clearing_date: Optional[str] = None

    model_config = {"use_enum_values": True}
