"""
The Yalam (Panther) web API, as its own site calls it: sign in, list the units a login can see, and
read one week of constraints and absences. A signed-in session is an HttpOnly cookie, kept by the
httpx client between calls.

Failures become AppErrors the scheduler can act on: a wrong login, a login with two-factor
authentication (it needs a code the server can't type), or Yalam not answering as expected.
Passwords, cookies and response bodies are never logged.

Yalam drops connections from outside Israel, so with YALAM_PROXY_URL set every call goes through that
Israeli forward proxy (HTTPS through CONNECT, so the proxy never sees the traffic). The URL holds the
proxy's password and is never logged.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, List, Optional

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


def _fetch_failed(what: str) -> AppError:
    return AppError(ErrorCode.EXTERNAL_FETCH_FAILED, f"Yalam did not return the {what}", status_code=502)


def _week_range(start_of_week: date) -> dict:
    # Yalam's own page sends each day as midnight UTC, Sunday to Saturday
    end_of_week = start_of_week + timedelta(days=6)
    return {
        "fromDate": f"{start_of_week.isoformat()}T00:00:00.000Z",
        "toDate": f"{end_of_week.isoformat()}T00:00:00.000Z",
    }


class YalamClient:
    """One Yalam session. Use it as a context manager, and call login() first."""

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

    def __enter__(self) -> "YalamClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self._http.close()

    def login(self, username: str, password: str) -> None:
        """Signs in. Raises EXTERNAL_LOGIN_FAILED for a wrong login, EXTERNAL_TWO_FACTOR when it needs a code."""
        try:
            response = self._http.post("/login", json={"username": username, "password": password})
        except httpx.HTTPError as e:
            logger.warning(f"Yalam login request failed: {type(e).__name__}")
            raise _fetch_failed("login page") from e

        # A wrong login is still a 200, without success: true
        if response.status_code not in (200, 400, 401, 403):
            logger.warning(f"Yalam login answered {response.status_code}")
            raise _fetch_failed("login page")
        body = self._json_or_none(response)
        if not isinstance(body, dict):
            body = {}

        if body.get("pending2FA") or body.get("needs2FASetup"):
            raise AppError(
                ErrorCode.EXTERNAL_TWO_FACTOR,
                "This Yalam login uses two-factor authentication, which the sync can't complete",
            )
        if body.get("success") is not True:
            raise AppError(ErrorCode.EXTERNAL_LOGIN_FAILED, "Yalam rejected the username or password")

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

    def _get_list(self, path: str, params: dict, what: str) -> List[Any]:
        try:
            response = self._http.get(_WORK_ARRANGEMENT + path, params=params)
        except httpx.HTTPError as e:
            logger.warning(f"Yalam request for the {what} failed: {type(e).__name__}")
            raise _fetch_failed(what) from e

        body = self._json_or_none(response) if response.status_code == 200 else None
        if not isinstance(body, list) or not all(isinstance(item, dict) for item in body):
            logger.warning(f"Yalam answered the {what} request with {response.status_code} and an unexpected body")
            raise _fetch_failed(what)
        return body

    @staticmethod
    def _json_or_none(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError:
            return None
