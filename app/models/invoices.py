"""
app/models/invoices.py
=======================
Pydantic response models for the open invoices endpoint.
Mirrors the OpenInvoice dataclass from queries.py.
"""

from typing import Optional
from pydantic import BaseModel


class OpenInvoiceItem(BaseModel):
    # Journal entry (the receivable side)
    journal_id:          str
    company_code:        str
    fiscal_year:         str
    accounting_document: str
    posted_amount:       Optional[float] = None
    currency:            str
    posting_date:        str
    customer:            str

    # Billing doc (None when no POSTED_TO predecessor exists)
    billing_doc_id:  Optional[str]   = None
    billing_amount:  Optional[float] = None
    billing_date:    Optional[str]   = None
    billing_type:    Optional[str]   = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "journal_id":          "JNL|ABCD|2025|9400000249",
                "company_code":        "ABCD",
                "fiscal_year":         "2025",
                "accounting_document": "9400000249",
                "posted_amount":       765.0,
                "currency":            "INR",
                "posting_date":        "2025-04-02T00:00:00.000Z",
                "customer":            "320000083",
                "billing_doc_id":      "90504248",
                "billing_amount":      216.1,
                "billing_date":        "2025-04-02T00:00:00.000Z",
                "billing_type":        "F2",
            }
        }
    }


class OpenInvoicesResponse(BaseModel):
    total:       int                  # total matching records before pagination
    limit:       int                  # page size applied
    offset:      int                  # starting index applied
    has_more:    bool                 # True when records exist beyond this page
    next_offset: Optional[int]        # pass as offset to fetch next page; None when on last page
    invoices:    list[OpenInvoiceItem]

    model_config = {
        "json_schema_extra": {
            "example": {
                "total":       3,
                "limit":       50,
                "offset":      0,
                "has_more":    False,
                "next_offset": None,
                "invoices": [
                    {
                        "journal_id":          "JNL|ABCD|2025|9400000249",
                        "company_code":        "ABCD",
                        "fiscal_year":         "2025",
                        "accounting_document": "9400000249",
                        "posted_amount":       765.0,
                        "currency":            "INR",
                        "posting_date":        "2025-04-02T00:00:00.000Z",
                        "customer":            "320000083",
                        "billing_doc_id":      "90504248",
                        "billing_amount":      216.1,
                        "billing_date":        "2025-04-02T00:00:00.000Z",
                        "billing_type":        "F2",
                    },
                    {
                        "journal_id":          "JNL|ABCD|2025|9400123662",
                        "company_code":        "ABCD",
                        "fiscal_year":         "2025",
                        "accounting_document": "9400123662",
                        "posted_amount":       870.48,
                        "currency":            "INR",
                        "posting_date":        "2025-04-30T00:00:00.000Z",
                        "customer":            "320000082",
                        "billing_doc_id":      "90628265",
                        "billing_amount":      245.9,
                        "billing_date":        "2025-04-30T00:00:00.000Z",
                        "billing_type":        "F2",
                    },
                ],
            }
        }
    }
