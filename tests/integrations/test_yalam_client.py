from datetime import date

import httpx
import pytest

from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.integrations import yalam_client
from app.integrations.yalam_client import (
    YalamClient, YalamExceptionCheck, YalamPendingSignIn, YalamUnit, YalamUnitOption, YalamWeekCell,
)
from tests.fake_yalam import MASKED_PHONE, PASSWORD, SMS_CODE, USERNAME, FakeYalam, post_row, week_days

UNIT = YalamUnit(customer_id=1021, branch_id=1276, comp_id=18496)
WEEK = date(2026, 11, 29)


def _error_code(call) -> ErrorCode:
    with pytest.raises(AppError) as caught:
        call()
    return caught.value.code


def test_login_keeps_the_session_for_later_requests():
    yalam = FakeYalam(employees=[{"EmpUniqID": 1, "Code": "90001", "requests": [], "fixed": []}])

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        employees = client.fetch_constraints(UNIT, WEEK)

    assert employees == yalam.employees
    login = yalam.requests_to("/login")[0]
    assert login.method == "POST"
    assert login.headers["content-type"] == "application/json"


def test_fetches_send_the_week_and_the_unit_like_yalams_own_page():
    yalam = FakeYalam()

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        client.fetch_constraints(UNIT, WEEK)
        client.fetch_absences(UNIT, WEEK)

    constraints = yalam.requests_to("/constraints-overview")[0].url.params
    assert dict(constraints) == {
        "fromDate": "2026-11-29T00:00:00.000Z", "toDate": "2026-12-05T00:00:00.000Z",
        "customerIdsArray": "1021", "branchIdsArray": "1276", "compIdsArray": "18496",
        "siteIdsArray": "-1", "employeeIdsArray": "-1",
    }
    absences = yalam.requests_to("/absences")[0].url.params
    assert absences["companyIdsArray"] == "18496"
    assert absences["fromDate"] == "2026-11-29T00:00:00.000Z"


def test_list_units_gives_every_company_with_its_customer_and_branch():
    yalam = FakeYalam()

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        units = client.list_units()

    assert units == [
        YalamUnitOption(UNIT, "לקוח", "סניף", "יחידה א"),
        YalamUnitOption(YalamUnit(1021, 1276, 18497), "לקוח", "סניף", "יחידה ב"),
    ]
    assert dict(yalam.requests_to("/band-comps")[0].url.params) == {"customerIdsArray": "1021", "branchIdsArray": "1276"}


def test_wrong_login_and_two_factor_are_told_apart():
    yalam = FakeYalam()
    with yalam.client() as client:
        assert _error_code(lambda: client.login(USERNAME, "wrong")) == ErrorCode.EXTERNAL_LOGIN_FAILED

    yalam.two_factor = True
    with yalam.client() as client:
        assert _error_code(lambda: client.login(USERNAME, PASSWORD)) == ErrorCode.EXTERNAL_TWO_FACTOR


# --- The SMS code ---

def test_a_login_with_a_code_is_signed_in_after_the_code():
    yalam = FakeYalam()
    yalam.sms = True

    with yalam.client() as client:
        pending = client.login(USERNAME, PASSWORD)
        assert (pending.masked_phone, yalam.sms_sent) == (MASKED_PHONE, 0)  # The password alone texts nobody
        client.send_sms_code(pending)
        client.verify_sms_code(pending, SMS_CODE)
        assert client.fetch_constraints(UNIT, WEEK) == []

    assert yalam.sms_sent == 1
    assert yalam.bodies_to("/2fa/send-sms-code") == [{"pendingToken": pending.token}]
    assert yalam.bodies_to("/2fa/verify") == [{"pendingToken": pending.token, "method": "sms", "code": SMS_CODE}]
    assert yalam.requests_to("/2fa/verify")[0].url.path == "/YLMNochcechut/api/api/2fa/verify"


def test_a_code_can_be_checked_by_another_client_with_the_pending_cookies():
    yalam = FakeYalam()
    yalam.sms = True
    with yalam.client() as client:
        pending = client.login(USERNAME, PASSWORD)
        client.send_sms_code(pending)
        cookies = client.session_cookies()

    with yalam.client() as client:
        client.resume_session(cookies)
        client.verify_sms_code(pending, SMS_CODE)
        assert client.fetch_constraints(UNIT, WEEK) == []


def test_a_wrong_code_and_a_login_to_finish_on_yalams_site_are_told_apart():
    yalam = FakeYalam()
    yalam.sms = yalam.needs_contact = True
    with yalam.client() as client:
        pending = client.login(USERNAME, PASSWORD)
        assert _error_code(lambda: client.verify_sms_code(pending, "000000")) == ErrorCode.EXTERNAL_CODE_INVALID
        assert _error_code(lambda: client.verify_sms_code(pending, SMS_CODE)) == ErrorCode.EXTERNAL_TWO_FACTOR


@pytest.mark.parametrize("answer, send_code, verify_code", [
    (httpx.Response(200, json={}), ErrorCode.EXTERNAL_FETCH_FAILED, ErrorCode.EXTERNAL_FETCH_FAILED),
    (httpx.Response(200, text="<html>"), ErrorCode.EXTERNAL_FETCH_FAILED, ErrorCode.EXTERNAL_FETCH_FAILED),
    (httpx.Response(400, json={"error": "no"}), ErrorCode.EXTERNAL_FETCH_FAILED, ErrorCode.EXTERNAL_CODE_INVALID),
    (httpx.Response(429, json={"error": "wait"}), ErrorCode.EXTERNAL_RATE_LIMITED, ErrorCode.EXTERNAL_RATE_LIMITED),
    (httpx.Response(503, text="down"), ErrorCode.EXTERNAL_FETCH_FAILED, ErrorCode.EXTERNAL_FETCH_FAILED),
])
def test_refusals_and_odd_answers_of_the_second_step(answer, send_code, verify_code):
    pending = YalamPendingSignIn(token="t", masked_phone="")
    with YalamClient(transport=httpx.MockTransport(lambda request: answer)) as client:
        assert _error_code(lambda: client.send_sms_code(pending)) == send_code
        assert _error_code(lambda: client.verify_sms_code(pending, SMS_CODE)) == verify_code


def test_tokens_and_codes_are_never_logged(caplog):
    caplog.set_level("DEBUG")
    yalam = FakeYalam()
    yalam.sms = True
    with yalam.client() as client:
        pending = client.login(USERNAME, PASSWORD)
        client.send_sms_code(pending)
        _error_code(lambda: client.verify_sms_code(pending, "000000"))
        client.verify_sms_code(pending, SMS_CODE)

    assert pending.token not in repr(pending)
    for secret in (pending.token, SMS_CODE, "000000", PASSWORD):
        assert secret not in caplog.text


def test_only_a_401_renews_a_resumed_session():
    status, renewals = 502, []
    with YalamClient(transport=httpx.MockTransport(lambda request: httpx.Response(status, text="x"))) as client:
        client.resume_session(httpx.Cookies(), renew=lambda: renewals.append(status))
        _error_code(lambda: client.fetch_constraints(UNIT, WEEK))
        assert renewals == []
        status = 401
        _error_code(lambda: client.fetch_constraints(UNIT, WEEK))
        assert renewals == [401]


def test_a_request_without_a_session_fails_to_fetch():
    yalam = FakeYalam()

    with yalam.client() as client:
        assert _error_code(lambda: client.fetch_constraints(UNIT, WEEK)) == ErrorCode.EXTERNAL_FETCH_FAILED


def test_network_errors_and_unexpected_answers_fail_to_fetch():
    def unreachable(request):
        raise httpx.ConnectError("no route")

    with YalamClient(transport=httpx.MockTransport(unreachable)) as client:
        assert _error_code(lambda: client.login(USERNAME, PASSWORD)) == ErrorCode.EXTERNAL_FETCH_FAILED

    yalam = FakeYalam()
    yalam.employees = {"not": "a list"}
    yalam.comps = [{"CompName": "בלי מזהה"}]
    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        assert _error_code(lambda: client.fetch_constraints(UNIT, WEEK)) == ErrorCode.EXTERNAL_FETCH_FAILED
        assert _error_code(client.list_units) == ErrorCode.EXTERNAL_FETCH_FAILED


def test_a_server_error_on_login_fails_to_fetch():
    with YalamClient(transport=httpx.MockTransport(lambda request: httpx.Response(503, text="down"))) as client:
        assert _error_code(lambda: client.login(USERNAME, PASSWORD)) == ErrorCode.EXTERNAL_FETCH_FAILED


def test_the_proxy_setting_routes_every_call_and_the_host_env_is_ignored(monkeypatch):
    built = {}
    monkeypatch.setattr(yalam_client.config, "YALAM_PROXY_URL", "http://user:secret@1.2.3.4:8888")
    monkeypatch.setattr(yalam_client.httpx, "Client", lambda **kwargs: built.update(kwargs))

    YalamClient()

    assert built["proxy"] == "http://user:secret@1.2.3.4:8888"
    assert built["trust_env"] is False


def test_without_the_setting_calls_go_direct(monkeypatch):
    built = {}
    monkeypatch.setattr(yalam_client.config, "YALAM_PROXY_URL", "")
    monkeypatch.setattr(yalam_client.httpx, "Client", lambda **kwargs: built.update(kwargs))

    YalamClient()

    assert built["proxy"] is None


def test_a_given_transport_is_kept_even_with_a_proxy_set(monkeypatch):
    # httpx would send through the proxy and skip the transport, so the fake Yalam would never answer
    monkeypatch.setattr(yalam_client.config, "YALAM_PROXY_URL", "http://user:secret@127.0.0.1:9")
    yalam = FakeYalam()

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)

    assert yalam.requests_to("/login")


# --- The work arrangement (the schedule export) ---

def test_times_and_dates_are_sent_the_way_yalams_page_sends_them():
    assert yalam_client.yalam_time("6:45") == "1970-01-01T06:45:00.000Z"
    assert yalam_client.yalam_time("22:45") == "1970-01-01T22:45:00.000Z"
    assert yalam_client.yalam_day(date(2026, 12, 13)) == "2026-12-13T03:00:00.000Z"


def test_fetch_week_reads_every_cell_with_the_recorded_query():
    yalam = FakeYalam()
    days = week_days(date(2026, 12, 13), 2)
    yalam.week_items = [post_row(122222, " מאבטח 1 בוקר ", 0, days, "06:45", "15:00"),
                        post_row(122222, " מאבטח 1 בוקר ", 1, days[:1], "06:45", "15:00")]
    uid = yalam.staff(122222, 1, days[0], 1088801, "06:45", "15:30")

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        cells = client.fetch_week(UNIT, date(2026, 12, 13))

    params = dict(yalam.requests_to("/api/work-arrangement")[0].url.params)
    assert params == {
        "fromDate": "2026-12-13T00:00:00.000Z", "toDate": "2026-12-19T00:00:00.000Z", "siteIdsArray": "-1",
        "employeeIdsArray": "-1", "companyIdsArray": "18496", "serviceManagerId": "-1", "supervisorId": "-1",
        "branchId": "-1", "hideEmpty": "0",
    }
    assert len(cells) == 3
    staffed = next(c for c in cells if c.employee_uniq_id is not None)
    assert staffed == YalamWeekCell(
        site_id=122222, site_name="מאבטח 1 בוקר", slot=1, day=days[0], employee_uniq_id=1088801,
        employee_name="emp 1088801", start="06:45", end="15:30", standard_start="06:45", standard_end="15:00",
        unique_id=uid,
    )
    assert all(c.unique_id == 0 and c.employee_name == "" for c in cells if c is not staffed)


def _clear_hours(cell: dict) -> None:
    cell.update(Start="", End="", StandardStart="", StandardEnd="")


def test_a_free_cell_without_hours_is_a_day_the_post_does_not_work():
    yalam = FakeYalam()
    days = week_days(date(2026, 12, 20), 2)
    yalam.week_items = [post_row(9109, "תגבור", 0, days, "06:45", "15:00")]
    _clear_hours(yalam.week_items[0]["Work"]["21-12-2026"])

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        cells = client.fetch_week(UNIT, date(2026, 12, 20))

    assert [(c.site_id, c.day) for c in cells] == [(9109, days[0])]


def test_a_staffed_row_without_hours_is_not_a_shift():
    # Yalam's חופשה (vacation) row: employees in it, and no hours at all
    yalam = FakeYalam()
    day = date(2026, 12, 20)
    yalam.week_items = [post_row(9109, "חופשה", 0, [day], "06:45", "15:00"),
                        post_row(122222, "מאבטח 1 בוקר", 0, [day], "06:45", "15:00")]
    yalam.staff(9109, 0, day, 1088801, "06:45", "15:00")
    _clear_hours(yalam.week_items[0]["Work"]["20-12-2026"])

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        cells = client.fetch_week(UNIT, day)

    assert [c.site_id for c in cells] == [122222]


def test_a_cell_with_only_some_of_its_hours_fails_to_fetch_and_logs_where(caplog):
    yalam = FakeYalam()
    day = date(2026, 12, 20)
    yalam.week_items = [post_row(9109, "תגבור", 0, [day], "06:45", "15:00")]
    yalam.staff(9109, 0, day, 1088801, "06:45", "15:00")
    yalam.week_items[0]["Work"]["20-12-2026"]["End"] = ""

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        assert _error_code(lambda: client.fetch_week(UNIT, day)) == ErrorCode.EXTERNAL_FETCH_FAILED

    assert "post 9109, slot 0, day 20-12-2026, staffed" in caplog.text
    assert "emp 1088801" not in caplog.text


def test_save_shift_sends_the_recorded_payload_and_returns_the_uid():
    yalam = FakeYalam()
    day = date(2026, 12, 13)
    yalam.week_items = [post_row(122222, "מאבטח 1 בוקר", 0, [day], "06:45", "15:00")]

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        uid = client.save_shift(0, 122222, 1033862, day, "06:45", "15:30", "06:45", "15:00")

    assert yalam.bodies_to("/UpdateShift") == [{
        "UID": 0, "SiteUniqID": 122222, "EmpUniqID": 1033862,
        "EnterTime": "1970-01-01T06:45:00.000Z", "ExitTime": "1970-01-01T15:30:00.000Z",
        "TekenEnter": "1970-01-01T06:45:00.000Z", "TekenExit": "1970-01-01T15:00:00.000Z",
        "ShiftDate": "2026-12-13T03:00:00.000Z", "isWS": 1, "NoteText": "",
    }]
    # Not under /api/work-arrangement: right under the API root, as Yalam's page calls it
    assert yalam.requests_to("/UpdateShift")[0].url.path == "/YLMNochcechut/api/UpdateShift"
    assert uid < 0 and yalam.staffed() == [(122222, 0, "13-12-2026", 1033862, "06:45", "15:30")]


def test_check_exceptions_sends_the_recorded_payload_and_reads_the_warnings():
    yalam = FakeYalam()
    day = date(2026, 12, 13)
    yalam.exception_warnings[(1033862, "2026-12-13")] = {"absenceWarn": True, "warnDesc": " חופשה "}

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        check = client.check_exceptions(0, 122222, 1033862, day, "06:45", "15:00", "06:45", "15:00")

    assert yalam.bodies_to("/CheckExceptions") == [{
        "UID": 0, "empUniqID": 1033862, "siteUniqID": 122222, "ShiftDate": "2026-12-13T03:00:00.000Z",
        "EnterTime": "1970-01-01T06:45:00.000Z", "ExitTime": "1970-01-01T15:00:00.000Z",
        "TekenOpen": "1970-01-01T06:45:00.000Z", "TekenClose": "1970-01-01T15:00:00.000Z", "SecSiteUniqID": None,
    }]
    assert check == YalamExceptionCheck(absence_warn=True, workday_warn=False, description="חופשה")


def test_a_refused_save_fails_to_push():
    yalam = FakeYalam()
    yalam.fail_update_for = {1033862}

    with yalam.client() as client:
        client.login(USERNAME, PASSWORD)
        code = _error_code(
            lambda: client.save_shift(0, 122222, 1033862, date(2026, 12, 13), "06:45", "15:00", "06:45", "15:00")
        )

    assert code == ErrorCode.EXTERNAL_PUSH_FAILED


@pytest.mark.parametrize("body", [[], {"Items": [{"Site": {"Id": 1}}]}, {"Items": [
    {"Site": {"Id": 1, "Index": 0}, "Work": {"13-12-2026": {"Employee": None, "Start": "25:00", "End": "15:00",
                                                          "StandardStart": "06:45", "StandardEnd": "15:00"}}}
]}])
def test_an_unexpected_week_fails_to_fetch(body):
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    with YalamClient(transport=httpx.MockTransport(answer)) as client:
        assert _error_code(lambda: client.fetch_week(UNIT, date(2026, 12, 13))) == ErrorCode.EXTERNAL_FETCH_FAILED


def test_an_unexpected_exception_check_fails_to_push():
    with YalamClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[[{"TotalCount": 0}]]))) as client:
        code = _error_code(
            lambda: client.check_exceptions(0, 1, 2, date(2026, 12, 13), "06:45", "15:00", "06:45", "15:00")
        )
    assert code == ErrorCode.EXTERNAL_PUSH_FAILED
