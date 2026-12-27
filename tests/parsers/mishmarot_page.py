"""Builds synthetic copies of Mishmarot's constraints page (m_change.asp). Never put real data here."""

CAN = "background-color-ilutzim-can background-important"
CANT = "background-color-ilutzim-cant background-important"
PREFER = "submitted-by-manager background-color-ilutzim-perfair-yes background-important"


def cell(day: str, tiv: int, status: str) -> str:
    """One shift of one day; `day` is YYYY-M-D, not zero padded, as on the page."""
    return (
        f'<td><table class="tiv-table"><tr><td class="tiv-names {status}" date="{day}" tivid="{tiv}">'
        '<a class="a-default">משמרת</a></td></tr></table></td>'
    )


def employee_row(oved_id: str, *cells: str, name: str = "", note: str = "", extra: str = "") -> str:
    """An employee's row; `note` is the markup of its last cell."""
    link = f'<td><a class="copyIlutsim with-icon" data-id="{oved_id}" data-name="{name}"></a></td>'
    return f'<tr class="ilutz-row" oved-id="{oved_id}">{link}{"".join(cells)}{extra}<td>{note}</td></tr>'


def constraints_page(*rows: str, week: str = "11/1/2026") -> str:
    """The page of one week; `week` is M/D/YYYY."""
    return (
        f'<html><body><div class="dep-name">מחלקה </div><input type="hidden" name="ss" value="{week}">'
        f'<table>{"".join(rows)}</table></body></html>'
    )
