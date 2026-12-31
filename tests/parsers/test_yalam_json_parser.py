import json
from datetime import date
from pathlib import Path

from app.core.enums import ConstraintType
from app.parsers.yalam_parser import parse_yalam_json, yalam_json_long_shifts, yalam_json_names

CANT = ConstraintType.CANNOT_WORK
WANT = ConstraintType.PREFER_TO

WEEK = date(2026, 11, 29)  # A Sunday
# A real answer of Yalam's constraints-overview, anonymized (codes 90001+, names and notes replaced)
FIXTURE = Path(__file__).parent / "fixtures" / "yalam_constraints_overview.json"


def _employee(code="90001", emp_id=1001, requests=(), fixed=()):
    """One row of the constraints-overview answer; requests are (day, zone, type), fixed are (day, zone)."""
    return {
        "EmpUniqID": emp_id, "Name": "עובד", "Code": code,
        "requests": [{"dayIndex": d, "timeZone": z, "requestType": t, "requestNote": None} for d, z, t in requests],
        "fixed": [{"dayType": d, "timeZone": z, "note": None} for d, z in fixed],
        "params": {},
    }


def _absence(emp_id, start, end, kind="ח"):
    return {"EmpUniqID": emp_id, "StartDate": f"{start}T00:00:00.000Z", "EndDate": f"{end}T00:00:00.000Z",
            "Kind": kind, "Caption": "חופשה"}


def test_real_answer_maps_requests_and_fixed_constraints():
    employees = json.loads(FIXTURE.read_text(encoding="utf-8"))

    parsed = parse_yalam_json(employees, [], WEEK)

    assert len(parsed) == 18
    assert parsed["90001"] == []
    # Fixed constraints only: every one is cannot work
    assert parsed["90004"] == [
        (0, 1, CANT), (0, 2, CANT), (1, 1, CANT), (1, 2, CANT), (2, 1, CANT), (2, 2, CANT),
        (3, 1, CANT), (3, 2, CANT), (4, 1, CANT), (4, 2, CANT), (5, 2, CANT), (6, 2, CANT),
    ]
    # Requests of type 3 (long shifts) aren't constraints: day 2 and day 3 keep only their evening
    assert parsed["90008"] == [
        (0, 0, CANT), (0, 1, WANT), (0, 2, CANT), (1, 0, CANT), (1, 1, CANT), (1, 2, WANT),
        (2, 2, CANT), (3, 2, CANT), (4, 0, CANT), (4, 1, WANT), (4, 2, CANT),
        (5, 0, CANT), (5, 1, WANT), (5, 2, WANT), (6, 0, WANT), (6, 1, WANT), (6, 2, CANT),
    ]


def test_a_request_to_work_overrides_a_fixed_constraint():
    employee = _employee(requests=[(3, 1, 1), (3, 2, 2)], fixed=[(3, 1), (3, 2), (3, 3)])

    assert parse_yalam_json([employee], [], WEEK) == {"90001": [(2, 0, WANT), (2, 1, CANT), (2, 2, CANT)]}


def test_absence_blocks_every_slot_of_its_days_in_the_week():
    absent = _employee(code="90001", emp_id=1001, requests=[(2, 1, 1)])
    away_since_last_week = _employee(code="90002", emp_id=1002)
    absences = [
        _absence(1001, "2026-11-30", "2026-12-01"),     # Monday and Tuesday
        _absence(1002, "2026-11-20", "2026-11-29", "מל"),  # Ends on Sunday
        _absence(5555, "2026-11-29", "2026-12-05"),     # Not one of the unit's employees
        {"EmpUniqID": 1002, "StartDate": None, "EndDate": None},
    ]

    parsed = parse_yalam_json([absent, away_since_last_week], absences, WEEK)

    assert parsed == {
        "90001": [(1, 0, CANT), (1, 1, CANT), (1, 2, CANT), (2, 0, CANT), (2, 1, CANT), (2, 2, CANT)],
        "90002": [(0, 0, CANT), (0, 1, CANT), (0, 2, CANT)],
    }


def test_entries_out_of_range_and_rows_without_a_code_are_skipped():
    employee = _employee(requests=[(8, 1, 2), (1, 4, 2), ("x", 1, 2), (1, 1, 9), (7, 3, 2)], fixed=[(0, 1)])
    no_code = _employee(code="  ", emp_id=1002, requests=[(1, 1, 2)])

    assert parse_yalam_json([employee, no_code], [], WEEK) == {"90001": [(6, 2, CANT)]}


def test_a_non_numeric_code_is_kept():
    """It then matches an employee's yalam_id, or is reported as missing, instead of vanishing."""
    employee = _employee(code=" A-17 ", requests=[(1, 1, 2)])

    assert parse_yalam_json([employee], [], WEEK) == {"A-17": [(0, 0, CANT)]}


def test_real_answer_maps_long_shifts():
    employees = json.loads(FIXTURE.read_text(encoding="utf-8"))

    parsed = yalam_json_long_shifts(employees)

    assert len(parsed) == 18
    assert {code: marks for code, marks in parsed.items() if marks} == {
        "90008": [(2, 0), (2, 1), (3, 0), (3, 1)],
        "90017": [(1, 0), (4, 0)],
    }


def test_long_shifts_out_of_range_repeated_or_without_a_code_are_skipped():
    employee = _employee(requests=[(7, 3, 3), (1, 1, 3), (1, 1, 3), (8, 1, 3), (1, 4, 3), ("x", 1, 3), (2, 1, 1)])
    no_code = _employee(code="  ", emp_id=1002, requests=[(1, 1, 3)])

    assert yalam_json_long_shifts([employee, no_code]) == {"90001": [(0, 0), (6, 2)]}


def test_names_are_read_by_code_and_empty_ones_left_out():
    named = {**_employee(code=" 90001 "), "Name": " עובד 1 "}
    unnamed = {**_employee(code="90002", emp_id=1002), "Name": None}
    no_code = {**_employee(code="", emp_id=1003), "Name": "בלי קוד"}

    assert yalam_json_names([named, unnamed, no_code]) == {"90001": "עובד 1"}
