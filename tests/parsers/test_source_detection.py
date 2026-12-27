from app.core.enums import ConstraintSource
from app.parsers.source_detection import detect_source
from tests.parsers.mishmarot_page import CANT, cell, constraints_page, employee_row

MISHMAROT = "<script>var ovedData = new Array(1);ovedData[1]={ovedId:'105737', ovedName:'א', comments: ''};</script>"
YALAM = '<table class="wac-table sticky"><tbody><tr><td class="wac-emp-col"></td></tr></tbody></table>'


def test_detects_a_mishmarot_export():
    assert detect_source(f"<html><body>{MISHMAROT}</body></html>") == ConstraintSource.MISHMAROT


def test_detects_a_yalam_export():
    assert detect_source(f"<html><body>{YALAM}</body></html>") == ConstraintSource.YALAM


def test_yalam_class_may_sit_among_others_and_in_single_quotes():
    assert detect_source("<TABLE id='t' class='grid wac-table'></TABLE>") == ConstraintSource.YALAM


def test_unknown_page_is_not_detected():
    assert detect_source("<html><body><table class='wac-table-old'></table>ovedData</body></html>") is None


def test_page_matching_both_systems_is_not_guessed():
    assert detect_source(MISHMAROT + YALAM) is None


def test_detects_the_mishmarot_constraints_page():
    page = constraints_page(employee_row("1001", cell("2026-11-1", 1, CANT)))
    assert detect_source(page) == ConstraintSource.MISHMAROT
