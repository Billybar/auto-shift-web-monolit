"""
The Yalam (Panther) web API, as its own site calls it: sign in, list the units a login can see,
read one week of constraints and absences, and read and fill one week of the work arrangement (the
schedule export). A signed-in session is an HttpOnly cookie, kept by the httpx client between calls.

A sign-in has a second step: after the password Yalam texts a code to the user's phone. login() then
returns the pending sign-in, send_sms_code() has Yalam send the text, and verify_sms_code() completes it.

Failures become AppErrors the scheduler can act on: a wrong login or code, a login whose verification
isn't set up in Yalam yet, or Yalam not answering as expected.
Passwords, codes, tokens, cookies and response bodies are never logged.

Yalam drops connections from outside Israel, so with YALAM_PROXY_URL set every call goes through that
Israeli forward proxy (HTTPS through CONNECT, so the proxy never sees the traffic). The URL holds the
proxy's password and is never logged.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, List, Optional, Tuple

import httpx

from app.core import config
from app.core.enums import ErrorCode
from app.core.errors import AppError

logger = logging.getLogger(__name__)

BASE_URL = "https://panther.ylm.co.il/YLMNochcechut/api"
_WORK_ARRANGEMENT = "/api/work-arrangement"
# Yalam's "all" in a filter list
_ALL = -1
TIMEOUT_SECONDS = 20
# Company lists fetched at once while listing units (polite to Yalam, fast enough for a few dozen)
_UNIT_FETCH_WORKERS = 4


@dataclass(frozen=True)
class YalamUnit:
    """The Yalam filter that selects one unit's employees: customer, branch and company ids."""
    customer_id: int
    branch_id: int
    comp_id: int


@dataclass(frozen=True)
class YalamUnitOption:
    """A unit the login can see, with its names, for the scheduler to pick from."""
    unit: YalamUnit
    customer_name: str
    branch_name: str
    comp_name: str


@dataclass(frozen=True)
class YalamPendingSignIn:
    """A sign-in whose password was accepted, waiting for the code Yalam texts to the phone."""
    token: str = field(repr=False)  # With the code it is as good as a session: never log it
    masked_phone: str  # As Yalam shows it; empty when it doesn't say


@dataclass(frozen=True)
class YalamWeekCell:
    """
    One cell of Yalam's work arrangement: a post (site) × slot × day. A post with 2 slots has 2 cells a
    day; a day with no cell means the post isn't staffed that day. Hours are "HH:MM".
    """
    site_id: int
    site_name: str
    slot: int
    day: date
    employee_uniq_id: Optional[int]  # None: the cell is free
    employee_name: str
    start: str
    end: str
    standard_start: str
    standard_end: str
    unique_id: int  # 0 for a free cell; the shift's UID otherwise


@dataclass(frozen=True)
class YalamExceptionCheck:
    """Yalam's warnings before a save: the employee is absent that day, or works another shift then."""
    absence_warn: bool
    workday_warn: bool
    description: str


def _fetch_failed(what: str) -> AppError:
    return AppError(ErrorCode.EXTERNAL_FETCH_FAILED, f"Yalam did not return the {what}", status_code=502)


def _push_failed(what: str) -> AppError:
    return AppError(ErrorCode.EXTERNAL_PUSH_FAILED, f"Yalam did not accept the {what}", status_code=502)


def yalam_time(hhmm: str) -> str:
    """A time of day as Yalam's page sends it: "06:45" → "1970-01-01T06:45:00.000Z"."""
    return f"1970-01-01T{_hhmm(hhmm)}:00.000Z"


def _hhmm(value: str) -> str:
    """Yalam's "6:45" or "06:45:00" as "06:45"; raises ValueError for anything else."""
    hours, minutes = str(value).strip().split(":")[:2]
    if not (0 <= int(hours) < 24 and 0 <= int(minutes) < 60):
        raise ValueError("time out of range")
    return f"{int(hours):02d}:{int(minutes):02d}"


def yalam_day(day: date) -> str:
    """A shift's date as Yalam's page sends it (Israel's midnight, in UTC hours)."""
    return f"{day.isoformat()}T03:00:00.000Z"


def _week_range(start_of_week: date) -> dict:
    # Yalam's own page sends each day as midnight UTC, Sunday to Saturday
    end_of_week = start_of_week + timedelta(days=6)
    return {
        "fromDate": f"{start_of_week.isoformat()}T00:00:00.000Z",
        "toDate": f"{end_of_week.isoformat()}T00:00:00.000Z",
    }


class YalamClient:
    """One Yalam session. Use it as a context manager, and call login() or resume_session() first."""

    # Yalam's answers to a sign-in step that say something about the login; anything else is a failure of its own
    _SIGN_IN_STATUSES = (200, 400, 401, 403)

    def __init__(self, transport: Optional[httpx.BaseTransport] = None, base_url: str = BASE_URL) -> None:
        # A proxy would route around the given transport (the tests' fake Yalam), so it applies only without one.
        # trust_env off: the setting is the one switch, and a host-wide HTTPS_PROXY never reroutes Yalam.
        proxy = (config.YALAM_PROXY_URL or None) if transport is None else None
        self._http = httpx.Client(
            base_url=base_url,
            transport=transport,
            proxy=proxy,
            trust_env=False,
            timeout=TIMEOUT_SECONDS,
            headers={"Accept": "application/json", "User-Agent": "AutoShift"},
        )
        # Signs in again when a resumed session turns out to be over; used at most once
        self._renew: Optional[Callable[[], None]] = None
        self._renew_lock = threading.Lock()

    def __enter__(self) -> "YalamClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self._http.close()

    def login(self, username: str, password: str) -> Optional[YalamPendingSignIn]:
        """
        Signs in. Returns None when that is all, or the pending sign-in when Yalam wants a code sent to the
        phone; nothing is sent yet (see send_sms_code). Raises EXTERNAL_LOGIN_FAILED for a wrong login, and
        EXTERNAL_TWO_FACTOR when Yalam can't text this login a code.
        """
        self._http.cookies.clear()  # An ended session's cookie must not travel next to the new one
        # A wrong login is still a 200, without success: true
        body = self._sign_in_step("/login", {"username": username, "password": password}, "login page")

        if body.get("pending2FA") or body.get("needs2FASetup"):
            token = body.get("pendingToken")
            if token and (body.get("smsEnrolled") or body.get("smsAllowed")):
                return YalamPendingSignIn(token=str(token), masked_phone=str(body.get("maskedPhone") or ""))
            raise self._verification_not_set_up()
        if body.get("success") is not True:
            raise AppError(ErrorCode.EXTERNAL_LOGIN_FAILED, "Yalam rejected the username or password")
        return None

    def send_sms_code(self, pending: YalamPendingSignIn) -> None:
        """Has Yalam text the code of a pending sign-in to the user's phone."""
        body = self._sign_in_step("/api/2fa/send-sms-code", {"pendingToken": pending.token}, "SMS code")
        if body.get("ok") is not True:
            logger.warning("Yalam refused to send an SMS code")
            raise _fetch_failed("SMS code")

    def verify_sms_code(self, pending: YalamPendingSignIn, code: str) -> None:
        """
        Completes a pending sign-in with the code from the SMS; this client is then signed in. Raises
        EXTERNAL_CODE_INVALID for a wrong code, and EXTERNAL_TWO_FACTOR when Yalam also wants the user to
        confirm their details on its site.
        """
        body = self._sign_in_step(
            "/api/2fa/verify", {"pendingToken": pending.token, "method": "sms", "code": code}, "code check",
        )
        if body.get("needsContact"):
            raise self._verification_not_set_up()
        if body.get("success") is True:
            return
        if not body.get("error"):
            logger.warning("Yalam answered the code check with an unexpected body")
            raise _fetch_failed("code check")
        raise AppError(ErrorCode.EXTERNAL_CODE_INVALID, "Yalam rejected the code")

    def _sign_in_step(self, path: str, payload: dict, what: str) -> dict:
        """One request of the sign-in. Returns Yalam's JSON answer, accepted or refused; {} when it has none."""
        try:
            response = self._http.post(path, json=payload)
        except httpx.HTTPError as e:
            logger.warning(f"Yalam request for the {what} failed: {type(e).__name__}")
            raise _fetch_failed(what) from e
        if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
            logger.warning(f"Yalam limits the requests for the {what}")
            raise AppError(
                ErrorCode.EXTERNAL_RATE_LIMITED, "Yalam asks to wait before trying again", status_code=429,
            )
        if response.status_code not in self._SIGN_IN_STATUSES:
            logger.warning(f"Yalam answered the {what} request with {response.status_code}")
            raise _fetch_failed(what)
        body = self._json_or_none(response)
        return body if isinstance(body, dict) else {}

    @staticmethod
    def _verification_not_set_up() -> AppError:
        return AppError(
            ErrorCode.EXTERNAL_TWO_FACTOR,
            "This Yalam login has to finish setting up its verification on Yalam's site",
        )

    def session_cookies(self) -> httpx.Cookies:
        """
        A copy of the session's cookies (or of a pending sign-in's), for resume_session. They are as secret
        as the password: never log them.
        """
        return httpx.Cookies(self._http.cookies)

    def resume_session(self, cookies: httpx.Cookies, renew: Optional[Callable[[], None]] = None) -> None:
        """
        Goes on with an earlier client's session instead of signing in. If Yalam has ended it (a 401),
        `renew` is called once, and the refused request is sent again. It should sign in again, or raise
        when it can't.
        """
        self._http.cookies = cookies
        self._renew = renew

    def list_units(self) -> List[YalamUnitOption]:
        """Every unit (customer, branch, company) the login can see, as Yalam's constraints page lists them."""
        customers = self._get_list("/cons-customers", {}, "customer list")
        branches = self._get_list("/cons-branches", {}, "branch list")

        options = []
        try:
            pairs = [(customer, branch) for customer in customers for branch in branches]
            queries = [
                {"customerIdsArray": int(customer["CustomerID"]), "branchIdsArray": int(branch["branchID"])}
                for customer, branch in pairs
            ]
            # One company list per (customer, branch): fetched a few at a time, so a login with many
            # of them doesn't add up to the web client's timeout. map keeps the order of the pairs.
            with ThreadPoolExecutor(max_workers=_UNIT_FETCH_WORKERS) as pool:
                comp_lists = list(pool.map(lambda q: self._get_list("/band-comps", q, "company list"), queries))
            for (customer, branch), comps in zip(pairs, comp_lists):
                for comp in comps:
                    options.append(YalamUnitOption(
                        unit=YalamUnit(int(customer["CustomerID"]), int(branch["branchID"]), int(comp["CompID"])),
                        customer_name=str(customer.get("CustomerName") or ""),
                        branch_name=str(branch.get("branchName") or ""),
                        comp_name=str(comp.get("CompName") or ""),
                    ))
        except (KeyError, TypeError, ValueError) as e:
            # An id is missing or isn't a number: Yalam changed its lists
            logger.warning(f"Yalam unit lists have an unexpected shape: {type(e).__name__}")
            raise _fetch_failed("unit list") from e
        return options

    def fetch_constraints(self, unit: YalamUnit, start_of_week: date) -> List[dict]:
        """The unit's employees with their requests and fixed constraints for the week."""
        return self._get_list("/constraints-overview", {
            **_week_range(start_of_week),
            "customerIdsArray": unit.customer_id,
            "branchIdsArray": unit.branch_id,
            "compIdsArray": unit.comp_id,
            "siteIdsArray": _ALL,
            "employeeIdsArray": _ALL,
        }, "constraints")

    def fetch_absences(self, unit: YalamUnit, start_of_week: date) -> List[dict]:
        """The unit's absences (vacation, reserve duty) that touch the week, as date ranges."""
        return self._get_list("/absences", {
            **_week_range(start_of_week),
            "serviceManagerId": _ALL,
            "companyIdsArray": unit.comp_id,
            "siteIdsArray": _ALL,
            "employeeIdsArray": _ALL,
        }, "absences")

    def fetch_week(self, unit: YalamUnit, start_of_week: date) -> List[YalamWeekCell]:
        """
        The unit's work arrangement for the week: every post's cells, staffed or free. Cells without any
        hours are left out: days a post doesn't work, and rows that aren't shifts, like חופשה (vacation).
        """
        body = self._get_json("", {
            **_week_range(start_of_week),
            "siteIdsArray": _ALL,
            "employeeIdsArray": _ALL,
            "companyIdsArray": unit.comp_id,
            "serviceManagerId": _ALL,
            "supervisorId": _ALL,
            "branchId": _ALL,
            "hideEmpty": 0,
        }, "work arrangement")

        cells = []
        # Where the reading got to, for the log: ids, day and hours only, never an employee's details
        where = "the list of posts"
        try:
            for item in body["Items"]:
                site = item["Site"]
                site_id = int(site["Id"])
                site_name = str(site.get("Name") or "").strip()
                slot = int(site.get("Index") or 0)
                for key, cell in item["Work"].items():
                    hours = {name: cell.get(name) for name in ("Start", "End", "StandardStart", "StandardEnd")}
                    employee = cell.get("Employee")
                    where = (f"post {site_id}, slot {slot}, day {key}, "
                             f"{'staffed' if employee else 'free'}, hours {hours}")
                    if not any(hours.values()):
                        continue  # Not a shift, even with an employee in it (see the docstring)
                    cells.append(YalamWeekCell(
                        site_id=site_id,
                        site_name=site_name,
                        slot=slot,
                        day=datetime.strptime(key, "%d-%m-%Y").date(),
                        employee_uniq_id=int(employee["Id"]) if employee else None,
                        employee_name=str(employee.get("Name") or "").strip() if employee else "",
                        start=_hhmm(cell["Start"]),
                        end=_hhmm(cell["End"]),
                        standard_start=_hhmm(cell["StandardStart"]),
                        standard_end=_hhmm(cell["StandardEnd"]),
                        unique_id=int(cell.get("UniqueId") or 0),
                    ))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            logger.warning(f"Yalam's work arrangement has an unexpected shape: {type(e).__name__} at {where}")
            raise _fetch_failed("work arrangement") from e
        return cells

    def check_exceptions(
            self, uid: int, site_id: int, emp_uniq_id: int, day: date, start: str, end: str,
            standard_start: str, standard_end: str,
    ) -> YalamExceptionCheck:
        """Yalam's own check before a save (its page runs it first): absence and double-shift warnings."""
        body = self._post("/CheckExceptions", {
            "UID": uid,
            "empUniqID": emp_uniq_id,
            "siteUniqID": site_id,
            "ShiftDate": yalam_day(day),
            "EnterTime": yalam_time(start),
            "ExitTime": yalam_time(end),
            "TekenOpen": yalam_time(standard_start),
            "TekenClose": yalam_time(standard_end),
            "SecSiteUniqID": None,
        }, "exception check")

        # The answer is a list of result sets; the warnings are the one row with absenceWarn
        rows = [row for result in (body if isinstance(body, list) else []) if isinstance(result, list)
                for row in result if isinstance(row, dict) and "absenceWarn" in row]
        if not rows:
            logger.warning("Yalam answered the exception check with an unexpected body")
            raise _push_failed("exception check")
        row = rows[0]
        return YalamExceptionCheck(
            absence_warn=bool(row.get("absenceWarn")),
            workday_warn=bool(row.get("workdayWarn")),
            description=str(row.get("warnDesc") or "").strip(),
        )

    def save_shift(
            self, uid: int, site_id: int, emp_uniq_id: int, day: date, start: str, end: str,
            standard_start: str, standard_end: str,
    ) -> int:
        """
        Puts the employee in the post on the day (uid 0: Yalam takes the post's next free slot), or
        changes the shift with that uid. Returns the shift's uid. The shift stays a draft until published.
        """
        body = self._post("/UpdateShift", {
            "UID": uid,
            "SiteUniqID": site_id,
            "EmpUniqID": emp_uniq_id,
            "EnterTime": yalam_time(start),
            "ExitTime": yalam_time(end),
            "TekenEnter": yalam_time(standard_start),
            "TekenExit": yalam_time(standard_end),
            "ShiftDate": yalam_day(day),
            "isWS": 1,
            "NoteText": "",
        }, "shift")
        try:
            return int(body[0]["resUID"])
        except (KeyError, IndexError, TypeError, ValueError) as e:
            logger.warning(f"Yalam answered a shift save with an unexpected body: {type(e).__name__}")
            raise _push_failed("shift") from e

    def _get_list(self, path: str, params: dict, what: str) -> List[Any]:
        body = self._get_json(path, params, what)
        if not isinstance(body, list) or not all(isinstance(item, dict) for item in body):
            logger.warning(f"Yalam answered the {what} request with an unexpected body")
            raise _fetch_failed(what)
        return body

    def _renew_session(self) -> bool:
        """Signs in again in place of a resumed session, once. False when there is nothing to renew."""
        with self._renew_lock:
            renew, self._renew = self._renew, None
            if renew is None:
                return False
            logger.info("The resumed Yalam session is over; signing in again")
            renew()
            return True

    def _get_json(self, path: str, params: dict, what: str) -> Any:
        status_code, body = self._try_get(path, params, what)
        # Only a 401 means the session is over. A new sign-in may cost the user an SMS code, so any other
        # odd answer isn't worth one.
        if status_code == httpx.codes.UNAUTHORIZED and self._renew_session():
            status_code, body = self._try_get(path, params, what)
        if body is None:
            logger.warning(f"Yalam answered the {what} request with {status_code} and an unexpected body")
            raise _fetch_failed(what)
        return body

    def _try_get(self, path: str, params: dict, what: str) -> Tuple[int, Any]:
        """The answer's status and JSON body; no body when it isn't a 200 with JSON."""
        try:
            response = self._http.get(_WORK_ARRANGEMENT + path, params=params)
        except httpx.HTTPError as e:
            logger.warning(f"Yalam request for the {what} failed: {type(e).__name__}")
            raise _fetch_failed(what) from e
        return response.status_code, self._json_or_none(response) if response.status_code == 200 else None

    def _post(self, path: str, payload: dict, what: str) -> Any:
        # The writes sit right under BASE_URL, not under the work-arrangement path
        try:
            response = self._http.post(path, json=payload)
            # Only a 401 is sent again: Yalam refused it unread. After a timeout or any other answer the
            # shift may have been saved, and a second add would double it.
            if response.status_code == httpx.codes.UNAUTHORIZED and self._renew_session():
                response = self._http.post(path, json=payload)
        except httpx.HTTPError as e:
            logger.warning(f"Yalam request to save the {what} failed: {type(e).__name__}")
            raise _push_failed(what) from e
        if response.status_code != 200:
            logger.warning(f"Yalam answered the {what} save with {response.status_code}")
            raise _push_failed(what)
        return self._json_or_none(response)

    @staticmethod
    def _json_or_none(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError:
            return None
