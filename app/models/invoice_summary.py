"""
app/models/invoice_summary.py
==============================
Response models for GET /api/v1/invoices/summary.
"""

from pydantic import BaseModel


class InvoiceGroupSummary(BaseModel):
    count:                int
    total_posted_amount:  float   # sum of journal entry amounts
    total_billing_amount: float   # sum of billing doc amounts (0 where billing doc absent)
    currency:             str     # currency of the group; "MIXED" if more than one


class InvoiceSummaryResponse(BaseModel):
    total_open:           int
    total_posted_amount:  float
    total_billing_amount: float
    currency:             str
    by_company:           dict[str, InvoiceGroupSummary]
    by_customer:          dict[str, InvoiceGroupSummary]
