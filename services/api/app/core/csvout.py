"""CSV export for list endpoints (blueprint §15): `?format=csv` returns the same rows as a download."""

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi.responses import Response
from pydantic import BaseModel

Format = Literal["json", "csv"]


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(timespec="seconds")
    if isinstance(v, date | Decimal):
        return str(v)
    if isinstance(v, list | tuple):
        return "; ".join(_cell(x) for x in v)
    text = str(v)
    # Spreadsheet formula injection: a leading = + - @ would be evaluated by Excel or Sheets.
    return "'" + text if text[:1] in ("=", "+", "-", "@") and not _is_number(text) else text


def _is_number(text: str) -> bool:
    try:
        Decimal(text)
    except ArithmeticError:
        return False
    except ValueError:
        return False
    return True


def csv_response(rows: Iterable[BaseModel | dict[str, Any]], filename: str, model: type[BaseModel] | None = None,
                 columns: Sequence[str] | None = None) -> Response:
    """`model` gives the header row when there are no rows."""
    dicts = [r.model_dump() if isinstance(r, BaseModel) else r for r in rows]
    cols = list(columns or (dicts[0].keys() if dicts else model.model_fields if model else []))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(cols)
    for d in dicts:
        writer.writerow([_cell(d.get(c)) for c in cols])
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "-_.") or "export.csv"
    return Response(content=buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})
