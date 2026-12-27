from datetime import date

import pytest

from app.core.enums import ConstraintType
from app.parsers.mishmarot_constraints_parser import (
    is_mishmarot_constraints_page, parse_mishmarot_constraints_page,
)
from tests.parsers.mishmarot_page import CAN, CANT, PREFER, cell, constraints_page, employee_row

CANNOT_WORK, PREFER_TO = ConstraintType.CANNOT_WORK, ConstraintType.PREFER_TO


def test_reads_marks_by_the_cells_own_date_and_shift():
    page = parse_mishmarot_constraints_page(constraints_page(employee_row(
        "1001",
        # Out of order on purpose: the date decides, not the position
        cell("2026-11-7", 4, CANT), cell("2026-11-1", 1, CANT), cell("2026-11-2", 5, PREFER),
        cell("2026-11-3", 1, CAN), cell("2026-11-4", 3, f"submitted-by-manager {CANT}"),
        name="עובד א",
    )))

    assert page.week_start == date(2026, 11, 1)
    assert page.department == "מחלקה"
    assert page.constraints == {
        "1001": [(6, 2, CANNOT_WORK), (0, 0, CANNOT_WORK), (1, 1, PREFER_TO), (3, 1, CANNOT_WORK)],
    }
    assert page.names == {"1001": "עובד א"}
    assert page.unrecognized_cells == 0


def test_a_week_that_crosses_a_month():
    page = parse_mishmarot_constraints_page(constraints_page(
        employee_row("1001", cell("2026-11-29", 1, CANT), cell("2026-12-5", 4, CANT)), week="11/29/2026"))
    assert page.constraints["1001"] == [(0, 0, CANNOT_WORK), (6, 2, CANNOT_WORK)]


def test_a_midweek_date_means_its_week():
    page = parse_mishmarot_constraints_page(constraints_page(
        employee_row("1001", cell("2026-11-1", 1, CANT)), week="11/4/2026"))
    assert page.week_start == date(2026, 11, 1)


def test_the_scripts_totals_row_does_not_overwrite_the_last_employee():
    totals = '<tr class="ilutz-row" oved-id="0101"><td>5</td></tr>'
    page = parse_mishmarot_constraints_page(constraints_page(
        employee_row("0101", cell("2026-11-1", 1, CANT)), totals))
    assert page.constraints == {"0101": [(0, 0, CANNOT_WORK)]}


def test_the_mobile_copies_of_the_marks_are_ignored():
    mobile = f'<td><div class="displayOnMobile1000 tiv-names {CANT}" tivid="4" date="2026-11-2"></div></td>'
    page = parse_mishmarot_constraints_page(constraints_page(
        employee_row("1001", cell("2026-11-1", 1, CAN), extra=mobile)))
    assert page.constraints == {"1001": []}


@pytest.mark.parametrize("first, second", [(CANT, PREFER), (PREFER, CANT)])
def test_cannot_wins_when_two_shift_types_share_a_slot(first, second):
    page = parse_mishmarot_constraints_page(constraints_page(
        employee_row("1001", cell("2026-11-1", 3, first), cell("2026-11-1", 5, second))))
    assert page.constraints["1001"] == [(0, 1, CANNOT_WORK)]


def test_cells_it_does_not_understand_are_counted_not_read_as_available():
    special_day = '<td><table class="tiv-table addSpecielDateClass"><tr><td>חופש</td></tr></table></td>'
    page = parse_mishmarot_constraints_page(constraints_page(employee_row(
        "1001",
        cell("2026-11-1", 1, "some-new-status"),   # status
        cell("2026-11-1", 9, CANT),                # shift type
        cell("2026-11-20", 1, CANT),               # not this week
        cell("2026-11-2", 1, CANT),
        extra=special_day,
    )))
    assert page.constraints["1001"] == [(1, 0, CANNOT_WORK)]
    assert page.unrecognized_cells == 4


def test_notes():
    a_cell = cell("2026-11-1", 1, CAN)
    page = parse_mishmarot_constraints_page(constraints_page(
        employee_row("1", a_cell, note='<span class="color-blue-over">שורה א<br>שורה ב &#128591;</span>'),
        employee_row("2", a_cell, note='<span class="color-blue-over"></span>'),
        employee_row("3", a_cell, note='<span class="color-dark-grey">*מחזורי</span>'),
        employee_row("4", a_cell, note='<span class="color-dark-grey">*מחזורי רק בקרים</span>'),
    ))
    assert page.notes == {"1": "שורה א\nשורה ב 🙏", "2": None, "3": None, "4": "רק בקרים"}


def test_a_page_without_its_week_is_refused():
    html = constraints_page(employee_row("1001", cell("2026-11-1", 1, CANT))).replace('name="ss"', 'name="other"')
    with pytest.raises(ValueError):
        parse_mishmarot_constraints_page(html)


def test_recognizes_only_the_constraints_page():
    assert is_mishmarot_constraints_page(constraints_page(employee_row("1", cell("2026-11-1", 1, CAN))))
    assert not is_mishmarot_constraints_page("<script>ovedData[1]={ovedId:'105737'}</script>")
    # The rows without the shift cells, and near-miss class names
    assert not is_mishmarot_constraints_page('<tr class="ilutz-row"><td class="tiv-names-old"></td></tr>')
