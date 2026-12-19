"""
2 shifts in one work day (EmployeeSettings.double_shift_pref): an employee who allows it may work
e.g. a morning and that night, still MIN_REST apart. 'normal' fines a short rest between them with
the location's rest_gap; 'dont_care' doesn't. Everyone else keeps to one shift a day.
"""
import pytest

from app.core.enums import ConstraintType, DoubleShiftPreference, SoftPreference
from app.core.models import Employee, EmployeeSettings, LocationWeights
from app.engine.employee_history import EmployeeHistoricalState
from tests.engine.helpers import QUIET, constraint, shift, solve, worked

# 8-hour shifts: morning to night is 8 hours of rest (short), the others touch (0 hours)
M, E, N = 1, 2, 3
SHIFTS = [shift(M, "06:00", "14:00"), shift(E, "14:00", "22:00"), shift(N, "22:00", "06:00")]

NOT_ALLOWED = DoubleShiftPreference.NOT_ALLOWED
NORMAL = DoubleShiftPreference.NORMAL
DONT_CARE = DoubleShiftPreference.DONT_CARE


def _settings(employee_id: int, double: DoubleShiftPreference, **kwargs) -> EmployeeSettings:
    # target_shifts=0: the default target, (min + max) // 2, can't be reached in the short weeks below
    values = dict(min_shifts_per_week=0, max_shifts_per_week=6, target_shifts=0)
    values.update(kwargs)
    return EmployeeSettings(employee_id=employee_id, double_shift_pref=double, **values)


def _employees(*ids):
    return [Employee(id=i, is_active=True) for i in ids or (1,)]


def _must_work(employee_id, *day_shifts):
    return [constraint(employee_id, d, [s], ConstraintType.MUST_WORK) for d, s in day_shifts]


def _one_employee_on(plan, double, *, shifts=SHIFTS, weights=None, states=None, forced=False, **settings):
    """Employee 1 alone, with demand for each (day, shift) of `plan`; forced=True makes them work each."""
    return solve(
        _employees(), shifts, {(s, d): 1 for d, s in plan},
        weights=weights or LocationWeights(**QUIET),
        settings={1: _settings(1, double, **settings)}, states=states,
        constraints=_must_work(1, *plan) if forced else None,
        num_days=max(d for d, _ in plan) + 1,
    )


@pytest.mark.parametrize("double", [NOT_ALLOWED, None])
def test_not_allowed_keeps_one_shift_a_day(double):
    """The default (and a missing setting): only one of the morning and the night is filled."""
    result = _one_employee_on([(0, M), (0, N)], double)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1
    assert len(result.unfilled) == 1


def test_dont_care_works_morning_and_night_with_no_fine():
    weights = LocationWeights(**{**QUIET, "rest_gap": 10})

    result = _one_employee_on([(0, M), (0, N)], DONT_CARE, weights=weights)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 2
    assert result.penalty == 0


@pytest.mark.parametrize("rest_gap_pref", [SoftPreference.DONT_CARE, SoftPreference.NORMAL, SoftPreference.AVOID])
def test_normal_pays_the_locations_rest_gap(rest_gap_pref):
    """The fine is the location's rest_gap as is, whatever the employee's rest_gap_pref."""
    weights = LocationWeights(**{**QUIET, "rest_gap": 10})

    result = _one_employee_on([(0, M), (0, N)], NORMAL, weights=weights, rest_gap_pref=rest_gap_pref)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 2
    assert result.penalty == 10


def test_normal_prefers_another_employee_for_the_night():
    """Employee 1 must work the morning; the night goes to employee 2, so no rest_gap is paid."""
    weights = LocationWeights(**{**QUIET, "rest_gap": 10})

    result = solve(
        _employees(1, 2), SHIFTS, {(M, 0): 1, (N, 0): 1}, weights=weights,
        settings={1: _settings(1, NORMAL), 2: _settings(2, NOT_ALLOWED)},
        constraints=_must_work(1, (0, M)), num_days=1,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == 0
    assert [a.employee_id for a in result.assignments if a.shift_id == N] == [2]


def test_less_than_min_rest_on_the_same_day_is_forbidden():
    """07:00-15:00, then 22:00: 7 hours of rest."""
    shifts = [shift(M, "07:00", "15:00"), shift(N, "22:00", "06:00")]

    result = _one_employee_on([(0, M), (0, N)], DONT_CARE, shifts=shifts)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1


def test_morning_and_evening_are_forbidden():
    """The evening starts when the morning ends: no rest at all."""
    result = _one_employee_on([(0, M), (0, E)], DONT_CARE)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1


def test_at_most_two_shifts_a_day():
    """With shifts far enough apart for 3, an employee still gets only 2 in one day."""
    shifts = [shift(1, "04:00", "05:00"), shift(2, "13:00", "14:00"), shift(3, "22:00", "23:00")]

    result = _one_employee_on([(0, 1), (0, 2), (0, 3)], DONT_CARE, shifts=shifts)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 2


def test_a_double_day_counts_twice_toward_the_weekly_maximum():
    result = _one_employee_on([(0, M), (0, N)], DONT_CARE, max_shifts_per_week=1)

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 1


def test_a_double_day_is_one_day_of_the_streak():
    """5 days in a row last week: a double on Sunday is the 6th day (allowed), Monday would be the 7th."""
    states = {1: EmployeeHistoricalState(employee_id=1, history_streak=5)}

    result = solve(
        _employees(), SHIFTS, {(M, 0): 1, (N, 0): 1, (E, 1): 1}, weights=LocationWeights(**QUIET),
        settings={1: _settings(1, DONT_CARE)}, states=states,
        constraints=_must_work(1, (0, M), (0, N)), num_days=2,
    )

    assert result.status == "OPTIMAL"
    assert sorted((a.day_idx, a.shift_id) for a in result.assignments) == [(0, M), (0, N)]
    assert [(u.day_idx, u.shift_id) for u in result.unfilled] == [(1, E)]


@pytest.mark.parametrize("two_rest_gaps_pref, expected", [
    (SoftPreference.NORMAL, 30), (SoftPreference.DONT_CARE, 0),
])
def test_morning_night_then_evening_is_two_short_rests_in_a_row(two_rest_gaps_pref, expected):
    """Morning + night on Sunday (8 hours apart), then Monday evening (8 hours after the night)."""
    weights = LocationWeights(**{**QUIET, "two_rest_gaps": 30})

    result = _one_employee_on(
        [(0, M), (0, N), (1, E)], DONT_CARE, weights=weights, forced=True,
        two_rest_gaps_pref=two_rest_gaps_pref,
    )

    assert result.status == "OPTIMAL"
    assert result.penalty == expected


def test_both_rests_are_fined_at_normal():
    """At 'normal' the same-day rest and the rest before Monday's evening each pay rest_gap, plus the pair."""
    weights = LocationWeights(**{**QUIET, "rest_gap": 10, "two_rest_gaps": 30})

    result = _one_employee_on([(0, M), (0, N), (1, E)], NORMAL, weights=weights, forced=True)

    assert result.status == "OPTIMAL"
    assert result.penalty == 10 + 10 + 30


def test_a_double_day_after_a_short_rest_from_last_week_is_a_pair():
    """Last week's evening ended Saturday 22:00; Sunday's morning is 8 hours later, then that night."""
    weights = LocationWeights(**{**QUIET, "two_rest_gaps": 30})
    states = {1: EmployeeHistoricalState(employee_id=1, last_shift_end=-2 * 60)}

    result = _one_employee_on([(0, M), (0, N)], DONT_CARE, weights=weights, states=states, forced=True)

    assert result.status == "OPTIMAL"
    assert result.penalty == 30


def test_a_wish_for_a_row_met_twice_counts_once():
    """A row with the morning and the night: getting both doesn't earn a bonus."""
    weights = LocationWeights(**{**QUIET, "prefer_to": 5})

    result = solve(
        _employees(), SHIFTS, {(M, 0): 1, (N, 0): 1}, weights=weights,
        settings={1: _settings(1, DONT_CARE)},
        constraints=[constraint(1, 0, [M, N], ConstraintType.PREFER_TO)], num_days=1,
    )

    assert result.status == "OPTIMAL"
    assert worked(result, 1) == 2
    assert result.penalty == 0
