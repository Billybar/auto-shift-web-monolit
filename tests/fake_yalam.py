"""
A stand-in for Yalam's web API, answering the way the real one did when inspected (2026-11-30):
a wrong login is a 200 without success: true, and a request without the session cookie is a 401.
Hand `transport` to YalamClient; `requests` records every request it got, and `on_request` (if set)
runs at the start of each one.
"""
import json
from typing import Callable, List, Optional

import httpx

from app.integrations import yalam_client

USERNAME = "scheduler1"  # ggignore: fake login for tests
PASSWORD = "correct-horse"  # ggignore: fake login for tests
_COOKIE = ".~.=session-1"


class FakeYalam:
    def __init__(self, employees: Optional[List[dict]] = None, absences: Optional[List[dict]] = None) -> None:
        self.username = USERNAME
        self.password = PASSWORD
        self.two_factor = False
        self.employees = employees or []
        self.absences = absences or []
        self.customers = [{"CustomerID": 1021, "CustomerName": "לקוח"}]
        self.branches = [{"branchID": 1276, "branchName": "סניף"}]
        self.comps = [{"CompID": 18496, "CompName": "יחידה א"}, {"CompID": 18497, "CompName": "יחידה ב"}]
        self.requests: List[httpx.Request] = []
        self.on_request: Optional[Callable[[], None]] = None
        self.transport = httpx.MockTransport(self._handle)

    def client(self) -> yalam_client.YalamClient:
        return yalam_client.YalamClient(transport=self.transport)

    def requests_to(self, path: str) -> List[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith(path)]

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
                return httpx.Response(200, json={"success": False, "user": None, "pending2FA": True})
            return httpx.Response(200, json={"success": True, "user": {"id": 1}}, headers={"Set-Cookie": f"{_COOKIE}; Path=/; HttpOnly"})

        if request.headers.get("cookie") != _COOKIE:
            return httpx.Response(401, json={"message": "Unauthorized"})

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
