"""
Weekend fairness (LocationWeights.weekend_fairness, EmployeeSettings.weekend_pref): weekend shifts pay
more, so they are split evenly over the last 4 weeks (EmployeeHistoricalState.weekend_shifts) and this
one. An employee's k-th weekend shift this week costs weight × (their weekend shifts before + k).
"""
import pytest

from app.core.enums import WeekendPreference
from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.employee_history import EmployeeHistoricalState
from app.engine.inputs import EngineAssignment, FreezeInput
from app.engine.weights import weekend_weight
from tests.engine.helpers import DEFAULT_POSITION, QUIET, shift, solve, worked

MORNING, EVENING, NIGHT = 1, 2, 3
SHIFTS = [shift(MORNING, "07:00", "15:00"), shift(EVENING, "15:00", "23:00"), shift(NIGHT, "23:00", "07:00")]
THURSDAY, FRIDAY, SATURDAY = 4, 5, 6
WEIGHTS = LocationWeights(**{**QUIET, "weekend_fairness": 2})
# Friday evening and Saturday evening: 2 weekend shifts on 2 days, so one employee can take both
TWO_WEEKEND_SHIFTS = {(EVENING, FRIDAY): 1, (EVENING, SATURDAY): 1}


def _employees(*ids):
    return [Employee(id=i, is_active=True) for i in ids]


def _settings(employee_id: int, level: WeekendPreference) -> EmployeeSettings:
    # target_shifts=0 and min 0, so the weekly limits don't steer who works
    return EmployeeSettings(
        employee_id=employee_id, min_shifts_per_week=0, max_shifts_per_week=6, target_shifts=0, weekend_pref=level,
    )


def _history(**weekend_shifts):
    """employee id (as e1=3) -> their weekend shifts in the 4 weeks before."""
    return {
        int(key[1:]): EmployeeHistoricalState(employee_id=int(key[1:]), weekend_shifts=count)
        for key, count in weekend_shifts.items()
    }


@pytest.mark.parametrize("level, expected", [
    (WeekendPreference.NOT_INTERESTED, 6),
    (WeekendPreference.NORMAL, 2),
    (WeekendPreference.VERY_INTERESTED, 0),
    (None, 2),
    ("not_interested", 6),
])
def test_weekend_weight_scales_the_base(level, expected):
    assert weekend_weight(2, level) == expected


def test_no_history_splits_the_weekend_evenly():
    """One shift each costs 2 + 2; both to one employee would cost 2 + 4."""
    result = solve(_employees(1, 2), SHIFTS, TWO_WEEKEND_SHIFTS, weights=WEIGHTS)

    assert result.status == "OPTIMAL"
    assert (worked(result, 1), worked(result, 2)) == (1, 1)
    assert result.penalty == 4


def test_the_employee_with_fewer_weekends_before_gets_them():
    """With 3 weekend shifts in the last 4 weeks, employee 1's next one costs 2 × 4; employee 2's 2 × 1, then 2 × 2."""
    result = solve(_employees(1, 2), SHIFTS, TWO_WEEKEND_SHIFTS, weights=WEIGHTS, states=_history(e1=3))

    assert result.status == "OPTIMAL"
    assert (worked(result, 1), worked(result, 2)) == (0, 2)
    assert result.penalty == 6


def test_very_interested_takes_the_weekend():
    settings = {1: _settings(1, WeekendPreference.VERY_INTERESTED), 2: _settings(2, WeekendPreference.NORMAL)}

    result = solve(_employees(1, 2), SHIFTS, TWO_WEEKEND_SHIFTS, weights=WEIGHTS, settings=settings, states=_history(e1=5))

    assert result.status == "OPTIMAL"
    assert (worked(result, 1), worked(result, 2)) == (2, 0)
    assert result.penalty == 0


def test_not_interested_loses_the_weekend_to_normal():
    """Neither worked a weekend before: 3 × 2 for employee 1, 2 for employee 2."""
    settings = {1: _settings(1, WeekendPreference.NOT_INTERESTED), 2: _settings(2, WeekendPreference.NORMAL)}

    result = solve(_employees(1, 2), SHIFTS, {(EVENING, FRIDAY): 1}, weights=WEIGHTS, settings=settings)

    assert result.status == "OPTIMAL"
    assert [a.employee_id for a in result.assignments] == [2]
    assert result.penalty == 2


def test_not_interested_still_works_the_weekend_when_nobody_else_can():
    """Not a block: the slot is filled anyway, at the higher cost."""
    settings = {1: _settings(1, WeekendPreference.NOT_INTERESTED)}

    result = solve(_employees(1), SHIFTS, {(EVENING, FRIDAY): 1}, weights=WEIGHTS, settings=settings)

    assert [a.employee_id for a in result.assignments] == [1]
    assert result.unfilled == []
    assert result.penalty == 6


def test_weight_zero_turns_it_off():
    weights = LocationWeights(**QUIET)

    result = solve(_employees(1, 2), SHIFTS, TWO_WEEKEND_SHIFTS, weights=weights, states=_history(e1=3))

    assert result.status == "OPTIMAL"
    assert result.penalty == 0


@pytest.mark.parametrize("shift_id, day, is_weekend", [
    (EVENING, FRIDAY, True),
    (NIGHT, FRIDAY, True),
    (MORNING, SATURDAY, True),
    (EVENING, SATURDAY, True),
    (MORNING, FRIDAY, False),
    (NIGHT, SATURDAY, False),
    (EVENING, THURSDAY, False),
])
def test_only_weekend_shifts_count(shift_id, day, is_weekend):
    """Friday evening / night and Saturday morning / evening, as in the limit_weekend_streak rule."""
    result = solve(_employees(1), SHIFTS, {(shift_id, day): 1}, weights=WEIGHTS)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1
    assert result.penalty == (2 if is_weekend else 0)


def test_a_night_shift_after_midnight_counts_by_its_work_day():
    """A 00:00 shift in Friday's column is Friday's night (the work day runs 04:00 → 04:00)."""
    shifts = [shift(1, "00:00", "08:00")]

    friday = solve(_employees(1), shifts, {(1, FRIDAY): 1}, weights=WEIGHTS)
    saturday = solve(_employees(1), shifts, {(1, SATURDAY): 1}, weights=WEIGHTS)

    assert (friday.penalty, saturday.penalty) == (2, 0)


def test_frozen_weekend_cards_count_and_stay_feasible():
    """
    Employee 1 is frozen on Friday evening and Friday night (2 shifts in one day, with no rest between
    them: both break hard rules). They count as 2 weekend shifts, so Saturday evening goes to employee 2.
    """
    board = (
        EngineAssignment(employee_id=1, shift_id=EVENING, position_id=DEFAULT_POSITION, day_idx=FRIDAY),
        EngineAssignment(employee_id=1, shift_id=NIGHT, position_id=DEFAULT_POSITION, day_idx=FRIDAY),
    )
    freeze = FreezeInput(board=board, single_cards=frozenset({(1, FRIDAY, EVENING), (1, FRIDAY, NIGHT)}))

    result = solve(
        _employees(1, 2), SHIFTS, {(EVENING, FRIDAY): 1, (NIGHT, FRIDAY): 1, (EVENING, SATURDAY): 1},
        weights=WEIGHTS, freeze=freeze,
    )

    assert result.status == "OPTIMAL"
    placed = {(a.employee_id, a.day_idx, a.shift_id) for a in result.assignments}
    assert placed == {(1, FRIDAY, EVENING), (1, FRIDAY, NIGHT), (2, SATURDAY, EVENING)}
    # Employee 1's 2 frozen shifts cost 2 + 4, employee 2's one 2
    assert result.penalty == 8
