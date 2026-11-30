from datetime import date

import httpx
import pytest

from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.integrations import yalam_client
from app.integrations.yalam_client import YalamClient, YalamUnit, YalamUnitOption
from tests.fake_yalam import PASSWORD, USERNAME, FakeYalam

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
