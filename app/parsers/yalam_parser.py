import logging
from bs4 import BeautifulSoup
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from app.core.enums import ConstraintType

# ===== Initialize the logger for this specific module ======
logger = logging.getLogger(__name__)
# ============================================================

# A cell's title starts with its slot name ("בוקר — לא יכול"); the slot is 0 = morning, 1 = evening,
# 2 = night (see constraints_import_service.SLOT_CATEGORIES). Other cells (e.g. a double shift) are skipped.
TITLE_TO_SLOT = {"בוקר": 0, "צהריים": 1, "ערב": 2}

# A cell's state is in its class; a cell without one means the employee can work.
# "fixed" is a permanent constraint ("אילוץ קבוע") and counts as cannot work. It is checked last, so a
# cell that is both fixed and want (Yalam's "רוצה למרות קבוע") stays a preference.
CLASS_TO_TYPE = {
    "cant": ConstraintType.CANNOT_WORK,
    "want": ConstraintType.PREFER_TO,
    "fixed": ConstraintType.CANNOT_WORK,
}


def parse_yalam_html(html_content: str) -> Dict[str, List[Tuple[int, int, ConstraintType]]]:
    """
    Parses the Yalam weekly constraints table (table.wac-table) and extracts employee constraints.
    Returns a dictionary mapping external Employee IDs (as strings) to a list of
    (day_index, shift_slot, constraint_type), where day 0 is Sunday.
    """
    soup = BeautifulSoup(html_content, 'html.parser')
    employee_constraints: Dict[str, List[Tuple[int, int, ConstraintType]]] = {}

    tbody = soup.select_one('table.wac-table tbody')
    if not tbody:
        logger.warning("Could not find the Yalam constraints table. Check the source format.")
        return employee_constraints

    for row in tbody.find_all('tr', recursive=False):
        code = row.select_one('td.wac-emp-col span.wac-code')
        if not code:
            continue

        emp_id = code.get_text(strip=True)
        if not emp_id.isdigit():
            continue

        constraints = []

        # One cell per day, Sunday to Saturday, after the employee cell
        day_cells = [td for td in row.find_all('td', recursive=False) if td.find('div', class_='wac-cells')]
        for day, day_cell in enumerate(day_cells):
            for cell in day_cell.find('div', class_='wac-cells').find_all('span', class_='wac-cell'):
                slot = TITLE_TO_SLOT.get(cell.get('title', '').split('—')[0].strip())
                if slot is None:
                    continue

                classes = cell.get('class', [])
                for css_class, constraint_type in CLASS_TO_TYPE.items():
                    if css_class in classes:
                        constraints.append((day, slot, constraint_type))
                        break

        # We add the employee even if the constraints list is empty,
        # as this might mean they cleared their constraints.
        employee_constraints[emp_id] = constraints

    constraints_count = sum(len(c) for c in employee_constraints.values())
    logger.info(f"Extracted {constraints_count} constraints for {len(employee_constraints)} employees.")

    return employee_constraints


def parse_yalam_html_names(html_content: str) -> Dict[str, str]:
    """
    The employee names of a Yalam weekly constraints table: employee code -> name, for the rows
    parse_yalam_html reads. Rows without a name are left out.
    """
    soup = BeautifulSoup(html_content, 'html.parser')
    names: Dict[str, str] = {}

    tbody = soup.select_one('table.wac-table tbody')
    if not tbody:
        return names

    for row in tbody.find_all('tr', recursive=False):
        code = row.select_one('td.wac-emp-col span.wac-code')
        name = row.select_one('td.wac-emp-col span.wac-name')
        if not code or not name:
            continue
        emp_id = code.get_text(strip=True)
        emp_name = name.get_text(strip=True)
        if emp_id.isdigit() and emp_name:
            names[emp_id] = emp_name

    return names


# Yalam's JSON API (the sync, app/integrations/yalam_client.py) gives each mark as numbers:
# a day 1-7 (Sunday to Saturday) and a time zone 1-3 (בוקר / צהריים / ערב), the slots above plus one.
# A request is 2 = cannot work, 1 = wants to, or 3 = can work a long shift ("יכול משמרת ארוכה"). The last
# is consent, not a constraint: yalam_json_long_shifts reads it. (The page behind the HTML export draws
# it as an empty cell, so parse_yalam_html can't see it.)
REQUEST_TYPE_TO_TYPE = {2: ConstraintType.CANNOT_WORK, 1: ConstraintType.PREFER_TO}
LONG_SHIFT_REQUEST_TYPE = 3
_SLOTS = range(3)


def _slot_key(day_number, zone_number) -> Optional[Tuple[int, int]]:
    """(day index, slot) from Yalam's 1-based numbers, or None when either is out of range."""
    try:
        day, slot = int(day_number) - 1, int(zone_number) - 1
    except (TypeError, ValueError):
        return None
    return (day, slot) if 0 <= day <= 6 and slot in _SLOTS else None


def _absent_days(absence: dict, start_of_week: date) -> List[int]:
    """The day indexes of the week inside an absence (its start and end dates both count)."""
    try:
        first = date.fromisoformat(str(absence["StartDate"])[:10])
        last = date.fromisoformat(str(absence["EndDate"])[:10])
    except (KeyError, ValueError):
        logger.warning("Skipped a Yalam absence without valid dates")
        return []
    return [day for day in range(7) if first <= start_of_week + timedelta(days=day) <= last]


def parse_yalam_json(
        employees: List[dict], absences: List[dict], start_of_week: date
) -> Dict[str, List[Tuple[int, int, ConstraintType]]]:
    """
    Turns Yalam's constraints-overview and absences answers for the week of start_of_week into the
    same mapping parse_yalam_html returns: employee code -> [(day_index, shift_slot, constraint_type)].
    Like the table Yalam draws:
    - a fixed constraint ("אילוץ קבוע") is cannot work, unless the employee asked to work that slot
      anyway ("רוצה למרות קבוע");
    - an absence (vacation, reserve duty) is cannot work on every slot of its days.
    """
    slots_by_code: Dict[str, Dict[Tuple[int, int], ConstraintType]] = {}
    code_by_emp_id: Dict[object, str] = {}

    for employee in employees:
        code = str(employee.get("Code") or "").strip()
        # Any code is kept, even a non-numeric one: it then matches an employee's yalam_id, or is
        # reported as missing (the HTML parser's digit check skips header rows, which JSON has none of)
        if not code:
            continue
        code_by_emp_id[employee.get("EmpUniqID")] = code
        slots = slots_by_code.setdefault(code, {})

        for fixed in employee.get("fixed") or []:
            key = _slot_key(fixed.get("dayType"), fixed.get("timeZone"))
            if key and slots.get(key) is None:
                slots[key] = ConstraintType.CANNOT_WORK

        requested: Dict[Tuple[int, int], ConstraintType] = {}
        for request in employee.get("requests") or []:
            constraint_type = REQUEST_TYPE_TO_TYPE.get(request.get("requestType"))
            key = _slot_key(request.get("dayIndex"), request.get("timeZone"))
            if constraint_type and key and requested.get(key) != ConstraintType.CANNOT_WORK:
                requested[key] = constraint_type
        # A request replaces the fixed constraint of its slot
        slots.update(requested)

    for absence in absences:
        code = code_by_emp_id.get(absence.get("EmpUniqID"))
        if code is None:
            continue  # Not one of this unit's employees
        for day in _absent_days(absence, start_of_week):
            for slot in _SLOTS:
                slots_by_code[code][(day, slot)] = ConstraintType.CANNOT_WORK

    employee_constraints = {
        code: [(day, slot, constraint_type) for (day, slot), constraint_type in sorted(slots.items())]
        for code, slots in slots_by_code.items()
    }
    constraints_count = sum(len(c) for c in employee_constraints.values())
    logger.info(f"Extracted {constraints_count} constraints for {len(employee_constraints)} employees from Yalam.")
    return employee_constraints


def yalam_json_long_shifts(employees: List[dict]) -> Dict[str, List[Tuple[int, int]]]:
    """
    The long-shift marks of Yalam's constraints-overview answer: employee code -> [(day_index, shift_slot)],
    for the codes parse_yalam_json reads. An employee without marks gets an empty list. A mark may sit on a
    slot that a fixed constraint or an absence blocks; the import leaves those out.
    """
    long_shifts: Dict[str, List[Tuple[int, int]]] = {}
    for employee in employees:
        code = str(employee.get("Code") or "").strip()
        if not code:
            continue
        keys = {
            _slot_key(request.get("dayIndex"), request.get("timeZone"))
            for request in employee.get("requests") or []
            if request.get("requestType") == LONG_SHIFT_REQUEST_TYPE
        }
        long_shifts[code] = sorted(key for key in keys if key is not None)
    return long_shifts


def yalam_json_names(employees: List[dict]) -> Dict[str, str]:
    """
    The employee names of Yalam's constraints-overview answer: employee code -> name, for the codes
    parse_yalam_json reads. Employees without a name are left out.
    """
    names: Dict[str, str] = {}
    for employee in employees:
        code = str(employee.get("Code") or "").strip()
        name = str(employee.get("Name") or "").strip()
        if code and name:
            names[code] = name
    return names
