import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
from bs4.element import Tag

from app.core.enums import ConstraintType
from app.parsers.mishmarot_parser import TIV_TO_SHIFT_INDEX, _clean_note

# ===== Initialize the logger for this specific module ======
logger = logging.getLogger(__name__)
# ============================================================

# A cell's status is its CSS class. The first match wins, so "cannot" beats the others.
_CLASS_TO_TYPE: Tuple[Tuple[str, Optional[ConstraintType]], ...] = (
    ("background-color-ilutzim-cant", ConstraintType.CANNOT_WORK),
    ("background-color-ilutzim-perfair-yes", ConstraintType.PREFER_TO),
    ("background-color-ilutzim-can", None),
)

# What only the constraints page (m_change.asp) has: employee rows, and a <td> per shift.
_ROW_SIGNATURE = re.compile(r"<tr\b[^>]*\bclass\s*=\s*[\"']?[^\"'>]*(?<![\w-])ilutz-row(?![\w-])", re.IGNORECASE)
_CELL_SIGNATURE = re.compile(r"<td\b[^>]*\bclass\s*=\s*[\"']?[^\"'>]*(?<![\w-])tiv-names(?![\w-])", re.IGNORECASE)


@dataclass
class MishmarotConstraintsPage:
    """One week of Mishmarot's constraints page; the mappings are by external employee ID."""
    week_start: date  # The Sunday
    department: Optional[str]
    constraints: Dict[str, List[Tuple[int, int, ConstraintType]]] = field(default_factory=dict)
    # None for an employee without a note (signals the DB to clear it)
    notes: Dict[str, Optional[str]] = field(default_factory=dict)
    names: Dict[str, str] = field(default_factory=dict)
    # Cells and special days whose meaning isn't known, so nothing was imported from them
    unrecognized_cells: int = 0


def is_mishmarot_constraints_page(html_content: str) -> bool:
    """Tells the constraints page (m_change.asp) from the schedule page mishmarot_parser reads."""
    return bool(_ROW_SIGNATURE.search(html_content) and _CELL_SIGNATURE.search(html_content))


def _week_start(soup: BeautifulSoup) -> date:
    """The Sunday of the page's week, from its hidden `ss` input (M/D/YYYY). Raises ValueError without one."""
    week_input = soup.select_one('input[name="ss"]')
    if week_input is None:
        raise ValueError("The Mishmarot constraints page doesn't say which week it shows")
    shown = datetime.strptime(str(week_input.get("value", "")).strip(), "%m/%d/%Y").date()
    return shown - timedelta(days=(shown.weekday() + 1) % 7)


def _cell_key(cell: Tag, week_start: date) -> Optional[Tuple[int, int]]:
    """(day index, slot) of a shift cell, or None when its date or shift type isn't one we know."""
    try:
        day = (datetime.strptime(str(cell.get("date", "")).strip(), "%Y-%m-%d").date() - week_start).days
        slot = TIV_TO_SHIFT_INDEX[int(str(cell.get("tivid", "")))]
    except (ValueError, KeyError):
        return None
    return (day, slot) if 0 <= day <= 6 else None


def _note(row: Tag) -> Optional[str]:
    """The employee's note for the week. A grey one starts with a marker of cyclic constraints."""
    for selector, is_cycle in (("span.color-blue-over", False), ("span.color-dark-grey", True)):
        span = row.select_one(selector)
        note = _clean_note(span.decode_contents(), is_cycle) if span else None
        if note:
            return note
    return None


def parse_mishmarot_constraints_page(html_content: str) -> MishmarotConstraintsPage:
    """
    Parses Mishmarot's constraints page: each employee's marks, weekly note and name, and the week and
    department shown. Every employee on the page gets an entry, also without marks (they may have
    cleared them). Raises ValueError when the page doesn't say which week it shows.
    """
    soup = BeautifulSoup(html_content, "html.parser")
    department = soup.select_one(".dep-name")
    page = MishmarotConstraintsPage(
        week_start=_week_start(soup),
        department=(department.get_text(" ", strip=True) or None) if department else None,
    )
    unrecognized: Counter = Counter()

    for row in soup.select("tr.ilutz-row[oved-id]"):
        # <td> only: the page's script repeats the marks as <div class="tiv-names"> for mobile
        cells = row.select("td.tiv-names")
        special_days = [
            table for table in row.select("table.addSpecielDateClass") if not table.select_one("td.tiv-names")
        ]
        # The script also adds a totals row under the last employee's id; it has no shift cells
        if not cells and not special_days:
            continue

        emp_id = str(row["oved-id"]).strip()  # A string: ids may start with 0
        unrecognized["special day"] += len(special_days)

        marks: Dict[Tuple[int, int], ConstraintType] = {}
        for cell in cells:
            classes = cell.get("class", [])
            key = _cell_key(cell, page.week_start)
            known = next((item for item in _CLASS_TO_TYPE if item[0] in classes), None)
            if key is None or known is None:
                unrecognized[" ".join(classes)] += 1
                continue
            constraint_type = known[1]
            # Two shift types can share a slot (afternoon and evening): "cannot" wins
            if constraint_type is not None and marks.get(key) != ConstraintType.CANNOT_WORK:
                marks[key] = constraint_type

        page.constraints[emp_id] = [(day, slot, mark) for (day, slot), mark in marks.items()]
        page.notes[emp_id] = _note(row)
        name_link = row.select_one("a.copyIlutsim[data-name]")
        name = str(name_link["data-name"]).strip() if name_link else ""
        if name:
            page.names[emp_id] = name

    page.unrecognized_cells = sum(unrecognized.values())
    if page.unrecognized_cells:
        logger.warning(f"Unrecognized cells on the Mishmarot constraints page, by class: {dict(+unrecognized)}")
    logger.info(
        f"Extracted {sum(len(marks) for marks in page.constraints.values())} constraints for "
        f"{len(page.constraints)} employees from the Mishmarot constraints page of {page.week_start}.")
    return page
