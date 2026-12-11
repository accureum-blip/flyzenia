"""Phase 7 units: invoice payment matching (FIFO) and CSV export."""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from pydantic import BaseModel

from app.core.csvout import csv_response
from app.modules.finance.invoicing import allocate

D = Decimal
AS_OF = date(2026, 6, 15)


def inv(number: str, total: str, issued: date, due: date) -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), invoice_number=number, total=D(total), issue_date=issued, due_date=due)


def test_allocate_pays_oldest_first_and_reports_status():
    may = inv("INV-001001", "100.00", date(2026, 5, 1), date(2026, 5, 31))
    june = inv("INV-001002", "80.00", date(2026, 6, 1), date(2026, 7, 1))
    july = inv("INV-001003", "50.00", date(2026, 6, 10), date(2026, 7, 10))
    out, unapplied = allocate([july, may, june], D("130.00"), AS_OF)
    assert out[may.id].paid == D("100.00") and out[may.id].status == "paid" and out[may.id].days_overdue == 0
    assert out[june.id].paid == D("30.00") and out[june.id].outstanding == D("50.00")
    assert out[june.id].status == "partially_paid"
    assert out[july.id].status == "open" and out[july.id].outstanding == D("50.00")
    assert unapplied == 0


def test_allocate_overdue_credit_notes_and_overpayment():
    old = inv("INV-001001", "100.00", date(2026, 4, 1), date(2026, 5, 1))
    note = inv("INV-001002", "-30.00", date(2026, 5, 1), date(2026, 5, 31))
    out, unapplied = allocate([old, note], D("0"), AS_OF)
    assert out[note.id].status == "credit_note" and out[note.id].outstanding == 0
    assert out[old.id].paid == D("30.00") and out[old.id].status == "overdue" and out[old.id].days_overdue == 45
    _, unapplied = allocate([old, note], D("90.00"), AS_OF)
    assert unapplied == D("20.00")


class Row(BaseModel):
    reference: str
    amount: Decimal
    note: str | None


def test_csv_response_neutralises_formulas_but_keeps_numbers():
    res = csv_response([Row(reference="=HYPERLINK(\"x\")", amount=D("-12.50"), note=None),
                        Row(reference="@SUM(A1)", amount=D("3"), note="+44 20")], "a b/../x.csv")
    assert res.media_type.startswith("text/csv")
    assert res.headers["content-disposition"] == 'attachment; filename="ab..x.csv"'
    lines = bytes(res.body).decode().splitlines()
    assert lines[0] == "reference,amount,note"
    assert lines[1] == "\"'=HYPERLINK(\"\"x\"\")\",-12.50,"
    assert lines[2] == "'@SUM(A1),3,'+44 20"


def test_csv_response_empty_list_still_has_headers():
    assert bytes(csv_response([], "x.csv", Row).body).decode() == "reference,amount,note\n"
