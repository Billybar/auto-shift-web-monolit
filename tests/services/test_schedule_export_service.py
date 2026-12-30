"""The schedule export to Yalam: the plan (pure), and a week exported to a fake Yalam."""
import datetime

import httpx
import pytest
from sqlalchemy import select

from app.core.credentials_crypto import encrypt_secret
from app.core.models import Assignment, ExternalAccount, User
from app.core.schemas import YalamPostLinkItem
from app.integrations.yalam_client import YalamWeekCell
from app.services import constraints_sync_service, schedule_export_service
from app.services.schedule_export_service import OurShift, PostLink, plan_export
from tests.factories import default_position, make_employee, make_location, make_position, make_shift
from tests.fake_yalam import PASSWORD, USERNAME, FakeYalam, post_row, reset_yalam_sessions, week_days

SUNDAY = datetime.date(2026, 12, 13)
MONDAY = SUNDAY + datetime.timedelta(days=1)
MORNING_POST, EVENING_POST, OTHER_POST = 122222, 130781, 229662


# ---------- plan_export (no DB, no HTTP) ----------

def _ours(employee_id=1, code="E1", shift_id=10, position_id=100, day=SUNDAY, start="06:45", end="15:00"):
    return OurShift(employee_id, f"emp {employee_id}", code, shift_id, position_id, day, start, end)


def _cell(site=MORNING_POST, slot=0, day=SUNDAY, uniq=None, start="06:45", end="15:00", uid=0):
    return YalamWeekCell(site, f"post {site}", slot, day, uniq, "", start, end, "06:45", "15:00", uid)


LINK = PostLink(MORNING_POST, "post 122222", 10, None)
CODES = {"E1": 501, "E2": 502, "E3": 503}


def test_a_new_shift_is_added_to_a_free_cell():
    plan = plan_export([_ours()], [LINK], CODES, [_cell(), _cell(slot=1)])

    assert [(c.shift.employee_id, c.site_id, c.emp_uniq_id, c.standard) for c in plan.adds] == [
        (1, MORNING_POST, 501, ("06:45", "15:00"))
    ]
    assert not (plan.updates or plan.unchanged or plan.skipped or plan.yalam_only)


def test_an_employee_already_there_is_unchanged_or_updated_by_hours():
    cells = [_cell(uniq=501, uid=-7), _cell(slot=1, uniq=502, end="14:00", uid=-8)]

    plan = plan_export([_ours(), _ours(employee_id=2, code="E2")], [LINK], CODES, cells)

    assert [c.cell.unique_id for c in plan.unchanged] == [-7]
    assert [(c.cell.unique_id, c.shift.end) for c in plan.updates] == [(-8, "15:00")]
    assert not plan.adds


def test_never_more_adds_than_free_cells():
    shifts = [_ours(employee_id=i, code=f"E{i}") for i in (1, 2, 3)]

    plan = plan_export(shifts, [LINK], CODES, [_cell(), _cell(slot=1, uniq=999, uid=-5)])

    assert [c.shift.employee_id for c in plan.adds] == [1]
    assert [(c.shift.employee_id, c.reason) for c in plan.skipped] == [(2, "no_free_slot"), (3, "no_free_slot")]
    # The stranger in the second slot is kept and listed
    assert [(c.emp_uniq_id, c.cell.unique_id) for c in plan.yalam_only] == [(999, -5)]


def test_a_shift_fills_its_posts_in_yalams_order():
    links = [PostLink(EVENING_POST, "b", 10, None), LINK]
    cells = [_cell(MORNING_POST), _cell(EVENING_POST)]  # Yalam lists the morning post first

    plan = plan_export([_ours(), _ours(employee_id=2, code="E2")], links, CODES, cells)

    assert [c.site_id for c in plan.adds] == [MORNING_POST, EVENING_POST]


def test_a_role_link_wins_over_the_every_role_link():
    links = [LINK, PostLink(OTHER_POST, "supervisors", 10, 200)]
    cells = [_cell(MORNING_POST), _cell(OTHER_POST)]

    plan = plan_export([_ours(position_id=200), _ours(employee_id=2, code="E2", position_id=100)], links, CODES, cells)

    assert sorted((c.shift.employee_id, c.site_id) for c in plan.adds) == [(1, OTHER_POST), (2, MORNING_POST)]


def test_skip_reasons():
    shifts = [
        _ours(employee_id=1, shift_id=99),               # no post holds this shift
        _ours(employee_id=2, code=None),                  # no Yalam code
        _ours(employee_id=3, code="NOPE"),                # not in the Yalam unit
        _ours(employee_id=4, code="E1", start=None),      # invalid hours
        _ours(employee_id=5, code="E2", day=MONDAY),      # the post has no cell on Monday
    ]

    plan = plan_export(shifts, [LINK], CODES, [_cell()])

    assert sorted((c.shift.employee_id, c.reason) for c in plan.skipped) == [
        (1, "not_linked"), (2, "no_yalam_code"), (3, "not_in_yalam_unit"), (4, "invalid_hours"), (5, "no_cell_that_day"),
    ]


def test_an_employee_moved_to_another_post_is_added_there_and_the_old_shift_is_kept():
    links = [LINK, PostLink(EVENING_POST, "evening", 20, None)]
    cells = [_cell(MORNING_POST, uniq=501, uid=-3), _cell(EVENING_POST, start="14:45", end="23:00")]

    plan = plan_export([_ours(shift_id=20, start="14:45", end="23:00")], links, CODES, cells)

    assert [c.site_id for c in plan.adds] == [EVENING_POST]
    assert [c.cell.unique_id for c in plan.yalam_only] == [-3]


def test_posts_that_are_not_linked_are_ignored():
    plan = plan_export([], [LINK], CODES, [_cell(OTHER_POST, uniq=777, uid=-1)])

    assert not plan.yalam_only


def test_links_of_another_yalam_unit_dont_disturb_the_plan():
    # The location spans two Yalam units; this week is of the unit that holds MORNING_POST only
    links = [LINK, PostLink(EVENING_POST, "other unit", 20, None)]
    shifts = [_ours(), _ours(employee_id=2, code="B7", shift_id=20, start="14:45", end="23:00")]

    plan = plan_export(shifts, links, CODES, [_cell()])

    assert [c.shift.employee_id for c in plan.adds] == [1]
    assert [(c.shift.employee_id, c.reason) for c in plan.skipped] == [(2, "not_in_yalam_unit")]
    assert not plan.yalam_only


def test_linked_post_count_counts_only_the_posts_of_the_unit():
    links = [LINK, PostLink(MORNING_POST, "post 122222", 11, 100), PostLink(EVENING_POST, "other unit", 20, None)]
    cells = [_cell(MORNING_POST), _cell(MORNING_POST, slot=1), _cell(OTHER_POST)]

    assert schedule_export_service.linked_post_count(links, cells) == 1
    assert schedule_export_service.linked_post_count([PostLink(EVENING_POST, "other unit", 20, None)], cells) == 0


def test_suggest_shift_needs_exactly_one_shift_with_the_hours():
    shifts = [(1, "6:45", "15:00"), (2, "14:45", "23:00"), (3, "14:45", "23:00"), (4, "bad", "x")]

    assert schedule_export_service.suggest_shift(("06:45", "15:00"), shifts) == 1
    assert schedule_export_service.suggest_shift(("14:45", "23:00"), shifts) is None
    assert schedule_export_service.suggest_shift(("22:45", "07:00"), shifts) is None


# ---------- export_week against a fake Yalam ----------

@pytest.fixture
def yalam(monkeypatch):
    fake = FakeYalam()
    monkeypatch.setattr(constraints_sync_service, "YalamClient", fake.client)
    reset_yalam_sessions()
    yield fake
    reset_yalam_sessions()


@pytest.fixture
def setup(db_session, yalam):
    """A location with a morning shift linked to a 2-slot post, 2 employees with Yalam codes, and a scheduler."""
    location = make_location(db_session)
    location.yalam_customer_id, location.yalam_branch_id, location.yalam_comp_id = 1021, 1276, 18496
    morning = make_shift(db_session, location, start="06:45", end="15:00")
    position = default_position(location)
    employees = [make_employee(db_session, location, [position]) for _ in range(2)]
    for i, employee in enumerate(employees, start=1):
        employee.yalam_id = f"9000{i}"
    user = User(email="s@test.com", first_name="S", last_name="C", hashed_password="x", role="scheduler")
    db_session.add(user)
    db_session.flush()
    db_session.add(ExternalAccount(
        user_id=user.id, source="yalam", username=USERNAME, password_encrypted=encrypt_secret(PASSWORD),
    ))
    schedule_export_service.save_links(db_session, location, [
        _link_item(MORNING_POST, morning.id),
    ])
    db_session.commit()

    yalam.employees = [{"EmpUniqID": 501, "Code": "90001"}, {"EmpUniqID": 502, "Code": "90002"}]
    days = week_days(SUNDAY)
    yalam.week_items = [post_row(MORNING_POST, "מאבטח 1 בוקר", slot, days, "06:45", "15:00") for slot in (0, 1)] + [
        post_row(OTHER_POST, "סייר קמפוס", 0, days, "06:45", "15:00"),
    ]
    return {"location": location, "shift": morning, "position": position, "employees": employees, "user": user}


def _link_item(site_id, shift_id, position_id=None):
    return YalamPostLinkItem(yalam_site_id=site_id, yalam_site_name=f"post {site_id}", shift_id=shift_id,
                             position_id=position_id)


def _assign(db, setup, employee, day, start=None, end=None):
    db.add(Assignment(
        location_id=setup["location"].id, employee_id=employee.id, shift_id=setup["shift"].id, date=day,
        position_id=setup["position"].id, start_time=start, end_time=end,
    ))
    db.commit()


def _export(db, setup, apply):
    return schedule_export_service.export_week(db, setup["user"], setup["location"], SUNDAY, apply=apply)


def test_preview_writes_nothing(db_session, yalam, setup):
    _assign(db_session, setup, setup["employees"][0], SUNDAY)

    result = _export(db_session, setup, apply=False)

    assert [(i.employee_id, i.date, i.yalam_site_id, i.start, i.end) for i in result.added] == [
        (setup["employees"][0].id, SUNDAY, MORNING_POST, "06:45", "15:00")
    ]
    assert not result.applied
    # One linked post of the two Yalam lists
    assert result.linked_posts == 1
    assert not yalam.requests_to("/UpdateShift") and not yalam.requests_to("/CheckExceptions")


def test_apply_saves_the_week_and_a_second_apply_sends_nothing(db_session, yalam, setup):
    first, second = setup["employees"]
    _assign(db_session, setup, first, SUNDAY)
    _assign(db_session, setup, second, SUNDAY, end="15:30")
    _assign(db_session, setup, first, MONDAY)

    result = _export(db_session, setup, apply=True)

    assert result.applied and len(result.added) == 3 and not result.failed
    assert yalam.staffed() == [
        (MORNING_POST, 0, "13-12-2026", 501, "06:45", "15:00"),
        (MORNING_POST, 0, "14-12-2026", 501, "06:45", "15:00"),
        (MORNING_POST, 1, "13-12-2026", 502, "06:45", "15:30"),
    ]
    # Teken* are the post's standard hours, whatever hours the employee works
    bodies = yalam.bodies_to("/UpdateShift")
    assert {(b["TekenEnter"], b["TekenExit"]) for b in bodies} == {("1970-01-01T06:45:00.000Z", "1970-01-01T15:00:00.000Z")}
    assert db_session.execute(select(ExternalAccount)).scalar_one().last_synced_at is not None

    again = _export(db_session, setup, apply=True)

    assert len(again.unchanged) == 3 and not again.added and not again.updated
    assert len(yalam.bodies_to("/UpdateShift")) == 3


def test_posts_preview_and_apply_share_one_sign_in(db_session, yalam, setup):
    _assign(db_session, setup, setup["employees"][0], SUNDAY)

    schedule_export_service.list_posts(db_session, setup["user"], setup["location"], SUNDAY)
    _export(db_session, setup, apply=False)
    # Someone takes a slot in Yalam after the preview: the apply still reads the week again
    yalam.staff(MORNING_POST, 0, SUNDAY, 502, "06:45", "15:00")
    result = _export(db_session, setup, apply=True)

    assert len(yalam.requests_to("/login")) == 1
    assert len(result.added) == 1 and [i.yalam_site_id for i in result.yalam_only] == [MORNING_POST]


def test_a_session_that_ends_during_an_apply_is_renewed_and_nothing_is_doubled(db_session, yalam, setup):
    first, second = setup["employees"]
    _assign(db_session, setup, first, SUNDAY)
    _assign(db_session, setup, second, SUNDAY)
    _export(db_session, setup, apply=False)

    def end_at_the_first_save():
        if len(yalam.requests_to("/UpdateShift")) == 1 and len(yalam.requests_to("/login")) == 1:
            yalam.end_sessions()

    yalam.on_request = end_at_the_first_save
    result = _export(db_session, setup, apply=True)

    assert len(result.added) == 2 and not result.failed
    assert len(yalam.requests_to("/login")) == 2
    assert [(slot, uniq) for _, slot, _, uniq, _, _ in yalam.staffed()] == [(0, 501), (1, 502)]


def test_a_session_that_ends_during_an_apply_and_needs_a_code_reports_what_was_saved(db_session, yalam, setup):
    first, second = setup["employees"]
    for day in (SUNDAY, MONDAY):
        _assign(db_session, setup, first, day)
        _assign(db_session, setup, second, day)
    _export(db_session, setup, apply=False)
    yalam.sms = True  # From here on a sign-in needs a code

    def end_after_the_first_save():
        if len(yalam.requests_to("/CheckExceptions")) == 2:
            yalam.end_sessions()

    yalam.on_request = end_after_the_first_save
    result = _export(db_session, setup, apply=True)

    assert (len(result.added), len(result.failed)) == (1, 3)
    # The first refusal stops the calls: one new sign-in, no text, nothing sent for the other shifts
    assert len(yalam.requests_to("/login")) == 2 and yalam.sms_sent == 0
    assert len(yalam.requests_to("/CheckExceptions")) == 2
    assert len(yalam.staffed()) == 1


def test_a_save_that_times_out_on_a_reused_session_is_not_sent_again(db_session, yalam, setup):
    _assign(db_session, setup, setup["employees"][0], SUNDAY)
    _export(db_session, setup, apply=False)

    def time_out_on_a_save():
        if yalam.requests[-1].url.path.endswith("/UpdateShift"):
            raise httpx.ReadTimeout("slow")

    yalam.on_request = time_out_on_a_save
    result = _export(db_session, setup, apply=True)

    assert len(result.failed) == 1 and not result.added
    assert len(yalam.requests_to("/UpdateShift")) == 1
    assert len(yalam.requests_to("/login")) == 1


def test_changed_hours_are_one_update(db_session, yalam, setup):
    first = setup["employees"][0]
    uid = yalam.staff(MORNING_POST, 0, SUNDAY, 501, "06:45", "15:00")
    _assign(db_session, setup, first, SUNDAY, start="07:00", end="15:00")

    result = _export(db_session, setup, apply=True)

    assert [(i.start, i.yalam_start) for i in result.updated] == [("07:00", "06:45")]
    assert [b["UID"] for b in yalam.bodies_to("/UpdateShift")] == [uid]
    assert yalam.staffed() == [(MORNING_POST, 0, "13-12-2026", 501, "07:00", "15:00")]


def test_yalam_only_shifts_are_kept_and_listed(db_session, yalam, setup):
    yalam.staff(MORNING_POST, 1, SUNDAY, 777, "06:45", "15:00")
    yalam.staff(OTHER_POST, 0, SUNDAY, 888, "06:45", "15:00")  # A post that isn't linked: not listed

    result = _export(db_session, setup, apply=True)

    assert [(i.employee_id, i.employee_name, i.yalam_site_id) for i in result.yalam_only] == [
        (None, "emp 777", MORNING_POST)
    ]
    assert len(yalam.staffed()) == 2


def test_an_absent_employee_is_skipped_and_a_double_shift_is_saved_with_a_warning(db_session, yalam, setup):
    first, second = setup["employees"]
    _assign(db_session, setup, first, SUNDAY)
    _assign(db_session, setup, second, SUNDAY)
    yalam.exception_warnings[(501, "2026-12-13")] = {"absenceWarn": True, "warnDesc": "חופשה"}
    yalam.exception_warnings[(502, "2026-12-13")] = {"workdayWarn": True, "warnDesc": "משמרת נוספת"}

    result = _export(db_session, setup, apply=True)

    assert [(i.employee_id, i.reason, i.detail) for i in result.skipped] == [(first.id, "absent", "חופשה")]
    assert [i.employee_id for i in result.added] == [second.id]
    assert [(i.employee_id, i.detail) for i in result.warnings] == [(second.id, "משמרת נוספת")]
    assert [s[3] for s in yalam.staffed()] == [502]


def test_a_failed_save_doesnt_stop_the_rest(db_session, yalam, setup):
    first, second = setup["employees"]
    _assign(db_session, setup, first, SUNDAY)
    _assign(db_session, setup, second, SUNDAY)
    yalam.fail_update_for = {501}

    result = _export(db_session, setup, apply=True)

    assert [i.employee_id for i in result.failed] == [first.id]
    assert [i.employee_id for i in result.added] == [second.id]
    assert [s[3] for s in yalam.staffed()] == [502]


def test_a_night_shift_after_midnight_goes_on_the_next_date(db_session, yalam, setup):
    location = setup["location"]
    night = make_shift(db_session, location, name="לילה", start="00:00", end="08:00")
    schedule_export_service.save_links(db_session, location, [
        _link_item(MORNING_POST, setup["shift"].id), _link_item(EVENING_POST, night.id),
    ])
    yalam.week_items.append(post_row(EVENING_POST, "לילה", 0, week_days(SUNDAY), "00:00", "08:00"))
    db_session.add(Assignment(
        location_id=location.id, employee_id=setup["employees"][0].id, shift_id=night.id, date=SUNDAY,
        position_id=setup["position"].id,
    ))
    db_session.commit()

    result = _export(db_session, setup, apply=False)

    assert [(i.date, i.yalam_site_id) for i in result.added] == [(MONDAY, EVENING_POST)]


# ---------- Links ----------

def test_save_links_is_the_desired_final_state(db_session, setup):
    location, shift = setup["location"], setup["shift"]
    supervisor = make_position(db_session, location, "אחמ\"ש")
    kept = schedule_export_service.get_links(db_session, location)[0]

    rows = schedule_export_service.save_links(db_session, location, [
        _link_item(MORNING_POST, shift.id), _link_item(OTHER_POST, shift.id, supervisor.id),
    ])

    assert [(r.yalam_site_id, r.position_id) for r in rows] == [(MORNING_POST, None), (OTHER_POST, supervisor.id)]
    assert rows[0].id == kept.id

    assert schedule_export_service.save_links(db_session, location, []) == []


def test_save_links_refuses_another_locations_shift(db_session, setup):
    other = make_location(db_session, name="Other")
    foreign = make_shift(db_session, other)

    with pytest.raises(schedule_export_service.InvalidLink):
        schedule_export_service.save_links(db_session, setup["location"], [_link_item(MORNING_POST, foreign.id)])
