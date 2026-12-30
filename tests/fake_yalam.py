"""
A stand-in for Yalam's web API, answering the way the real one did when inspected (2026-11-30):
a wrong login is a 200 without success: true, and a request without the session cookie is a 401.
Hand `transport` to YalamClient; `requests` records every request it got, and `on_request` (if set)
runs at the start of each one.

The work arrangement (recorded 2026-12-09): `week_items` is the week's Items, built with `post_row`;
`UpdateShift` writes into them the way Yalam does (an add takes the post's first free slot that day),
`exception_warnings` sets CheckExceptions' answer per (EmpUniqID, "YYYY-MM-DD"), and `fail_update_for`
makes UpdateShift answer 500 for an EmpUniqID. `end_sessions` makes Yalam forget every signed-in session.

With `sms`, a login waits for a code (read from Yalam's login page, 2026-12-30): the password step gives a
pending token, send-sms-code texts SMS_CODE (`sms_sent` counts the texts), and verify opens the session.
`needs_contact` makes verify send the user to Yalam's site. `two_factor` is a login that can't use SMS.
"""
import json
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Set, Tuple

import httpx

from app.integrations import yalam_client
from app.services import constraints_sync_service

USERNAME = "scheduler1"  # ggignore: fake login for tests
PASSWORD = "correct-horse"  # ggignore: fake login for tests
SMS_CODE = "482913"
MASKED_PHONE = "***-***4567"


def reset_yalam_sessions() -> None:
    """Forgets the service's sign-in counts, sessions and waiting sign-ins: user ids restart in every test."""
    constraints_sync_service._sign_ins_by_user.clear()
    constraints_sync_service._sessions_by_user.clear()
    constraints_sync_service._waiting_by_user.clear()


def post_row(site_id: int, name: str, slot: int, days: List[date], start: str, end: str) -> dict:
    """One row of the work arrangement: a post's slot, free on the given days."""
    return {
        "Site": {"Id": site_id, "Name": name, "Index": slot, "AutoCopyWS": False, "SiteDisplayOrder": 1},
        "Work": {
            day.strftime("%d-%m-%Y"): {
                "Index": slot, "Employee": None, "Start": start, "End": end, "StandardStart": start,
                "StandardEnd": end, "UniqueId": 0, "NoteText": None, "publishTime": None, "CubeRank": 1,
                "ExtraUid": None, "isShiftConfirmed": 1,
            }
            for day in days
        },
    }


def week_days(sunday: date, count: int = 7) -> List[date]:
    return [sunday + timedelta(days=i) for i in range(count)]


def _clock(iso: str) -> str:
    # "1970-01-01T06:45:00.000Z" -> "06:45"
    return iso[11:16]


class FakeYalam:
    def __init__(self, employees: Optional[List[dict]] = None, absences: Optional[List[dict]] = None) -> None:
        self.username = USERNAME
        self.password = PASSWORD
        self.two_factor = False
        self.sms = False
        self.needs_contact = False
        self.sms_sent = 0
        self._pending: Dict[str, str] = {}  # Pending token -> the cookie given with it
        self.employees = employees or []
        self.absences = absences or []
        self.customers = [{"CustomerID": 1021, "CustomerName": "לקוח"}]
        self.branches = [{"branchID": 1276, "branchName": "סניף"}]
        self.comps = [{"CompID": 18496, "CompName": "יחידה א"}, {"CompID": 18497, "CompName": "יחידה ב"}]
        self.week_items: List[dict] = []
        self.exception_warnings: Dict[Tuple[int, str], dict] = {}
        self.fail_update_for: Set[int] = set()
        self.names: Dict[int, str] = {}
        self._next_uid = 26340000
        self._sign_ins = 0
        self._sessions: Set[str] = set()
        self.requests: List[httpx.Request] = []
        self.on_request: Optional[Callable[[], None]] = None
        self.transport = httpx.MockTransport(self._handle)

    def client(self) -> yalam_client.YalamClient:
        return yalam_client.YalamClient(transport=self.transport)

    def end_sessions(self) -> None:
        self._sessions.clear()

    def requests_to(self, path: str) -> List[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith(path)]

    def bodies_to(self, path: str) -> List[dict]:
        return [json.loads(r.content) for r in self.requests_to(path)]

    def staff(self, site_id: int, slot: int, day: date, emp_uniq_id: int, start: str, end: str) -> int:
        """Puts an employee in a cell, as if a manager had entered them in Yalam. Returns the shift's UID."""
        cell = self._cell(site_id, slot, day)
        self._next_uid += 1
        cell.update(Employee={"Id": emp_uniq_id, "Name": self.names.get(emp_uniq_id, f"emp {emp_uniq_id}")},
                    Start=start, End=end, UniqueId=-self._next_uid)
        return -self._next_uid

    def staffed(self) -> List[Tuple[int, int, str, int, str, str]]:
        """(site, slot, "DD-MM-YYYY", EmpUniqID, start, end) of every staffed cell."""
        return sorted(
            (row["Site"]["Id"], row["Site"]["Index"], key, cell["Employee"]["Id"], cell["Start"], cell["End"])
            for row in self.week_items for key, cell in row["Work"].items() if cell["Employee"]
        )

    def _cell(self, site_id: int, slot: int, day: date) -> dict:
        row = next(r for r in self.week_items if r["Site"]["Id"] == site_id and r["Site"]["Index"] == slot)
        return row["Work"][day.strftime("%d-%m-%Y")]

    def _update_shift(self, body: dict) -> httpx.Response:
        if body["EmpUniqID"] in self.fail_update_for:
            return httpx.Response(500, text="error")
        key = date.fromisoformat(body["ShiftDate"][:10]).strftime("%d-%m-%Y")
        cells = [row["Work"][key] for row in self.week_items
                 if row["Site"]["Id"] == body["SiteUniqID"] and key in row["Work"]]
        if body["UID"] == 0:
            cell = next((c for c in cells if c["Employee"] is None), None)
            if cell is None:
                return httpx.Response(500, text="no free slot")
            self._next_uid += 1
            cell["UniqueId"] = -self._next_uid
        else:
            cell = next(c for c in cells if c["UniqueId"] == body["UID"])
        uniq = body["EmpUniqID"]
        cell.update(Employee={"Id": uniq, "Name": self.names.get(uniq, f"emp {uniq}")},
                    Start=_clock(body["EnterTime"]), End=_clock(body["ExitTime"]))
        return httpx.Response(200, json=[{"resUID": cell["UniqueId"]}])

    def _check_exceptions(self, body: dict) -> httpx.Response:
        warn = self.exception_warnings.get((body["empUniqID"], body["ShiftDate"][:10]), {})
        return httpx.Response(200, json=[
            [{"TotalCount": 0}], [], [],
            [{"absenceWarn": warn.get("absenceWarn", False), "workdayWarn": warn.get("workdayWarn", False),
              "warnDesc": warn.get("warnDesc", "")}],
        ])

    def _open_session(self) -> httpx.Response:
        self._sign_ins += 1
        cookie = f".~.=session-{self._sign_ins}"
        self._sessions.add(cookie)
        return httpx.Response(200, json={"success": True, "user": {"id": 1}},
                              headers={"Set-Cookie": f"{cookie}; Path=/; HttpOnly"})

    def _second_step(self, path: str, body: dict, cookie: Optional[str]) -> httpx.Response:
        token = body.get("pendingToken")
        if token not in self._pending or self._pending[token] != cookie:
            return httpx.Response(401, json={"error": "פג תוקף ההתחברות"})
        if path.endswith("/send-sms-code"):
            self.sms_sent += 1
            return httpx.Response(200, json={"ok": True})
        if (body.get("method"), body.get("code")) != ("sms", SMS_CODE):
            return httpx.Response(400, json={"error": "קוד שגוי"})
        del self._pending[token]
        if self.needs_contact:
            return httpx.Response(200, json={"needsContact": True, "contactToken": "contact-1"})
        return self._open_session()

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.on_request is not None:
            self.on_request()
        path = request.url.path.removeprefix("/YLMNochcechut/api")

        if path == "/login" and request.method == "POST":
            body = json.loads(request.content)
            if (body.get("username"), body.get("password")) != (self.username, self.password):
                return httpx.Response(200, json={"user": None, "message": "שם משתמש או סיסמה שגויים"})
            if self.two_factor:
                return httpx.Response(200, json={"success": False, "user": None, "pending2FA": True,
                                                 "pendingToken": "pending-0", "smsEnrolled": False, "smsAllowed": False})
            if self.sms:
                number = len(self._pending) + 1
                token, cookie = f"pending-token-{number}", f".~.=pending-{number}"
                self._pending[token] = cookie
                return httpx.Response(200, json={
                    "success": False, "user": None, "pending2FA": True, "pendingToken": token,
                    "smsEnrolled": True, "smsAllowed": True, "maskedPhone": MASKED_PHONE,
                }, headers={"Set-Cookie": f"{cookie}; Path=/; HttpOnly"})
            return self._open_session()

        if path in ("/api/2fa/send-sms-code", "/api/2fa/verify") and request.method == "POST":
            return self._second_step(path, json.loads(request.content), request.headers.get("cookie"))

        if request.headers.get("cookie") not in self._sessions:
            return httpx.Response(401, json={"message": "Unauthorized"})

        if path == "/UpdateShift" and request.method == "POST":
            return self._update_shift(json.loads(request.content))
        if path == "/CheckExceptions" and request.method == "POST":
            return self._check_exceptions(json.loads(request.content))
        if path == "/api/work-arrangement" and request.method == "GET":
            return httpx.Response(200, json={
                "Items": self.week_items, "Dates": [], "TotalMissing": 0, "TotalCount": 0,
                "roleMatchPolicy": 0, "canSetSiteOrder": False,
            })

        answers = {
            "/api/work-arrangement/cons-customers": self.customers,
            "/api/work-arrangement/cons-branches": self.branches,
            "/api/work-arrangement/band-comps": self.comps,
            "/api/work-arrangement/constraints-overview": self.employees,
            "/api/work-arrangement/absences": self.absences,
        }
        if path not in answers:
            return httpx.Response(404, text="Not found")
        return httpx.Response(200, json=answers[path])
