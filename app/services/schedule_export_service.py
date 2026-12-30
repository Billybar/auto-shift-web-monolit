"""
Exports a week of the schedule to Yalam's work arrangement (סידור עבודה), with the scheduler's saved
Yalam login and the location's Yalam unit (the same ones the constraints sync uses).

Yalam's week is a grid of posts (עמדות) × slots × days. The location says which of its shifts each post
holds (YalamPostLink). For each saved assignment of the week the export finds the employee's cell in a
linked post: unchanged when the hours match, updated when they don't, or added to a free cell.
The export only adds and updates: a shift that is only in Yalam stays, and the result lists it.
It never publishes; the manager publishes in Yalam.

Yalam's writes are one call per shift and not one transaction, so an apply reports what it saved and
what failed. It always works out the changes again on Yalam's live week; a preview is never reused.
Services flush; the endpoint commits. Before calling Yalam the read transaction is ended
(constraints_sync_service.yalam_session).
"""
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from app.core import schemas, shift_timing
from app.core.enums import ConstraintSource, ErrorCode
from app.core.errors import AppError
from app.core.models import Assignment, Employee, Location, Position, ShiftDefinition, User, YalamPostLink
from app.integrations.yalam_client import YalamClient, YalamWeekCell
from app.services import constraints_sync_service, default_constraints_service

logger = logging.getLogger(__name__)

_MINUTES_PER_DAY = 24 * 60


# ---------- The plan: pure, no DB and no HTTP ----------

@dataclass(frozen=True)
class OurShift:
    """A saved assignment, as the export needs it."""
    employee_id: int
    employee_name: str
    yalam_code: Optional[str]
    shift_id: int
    position_id: int
    # Yalam's date of the shift: the calendar day it starts on
    day: date
    # "HH:MM"; None when the shift's hours don't parse
    start: Optional[str]
    end: Optional[str]


@dataclass(frozen=True)
class PostLink:
    site_id: int
    site_name: str
    shift_id: int
    position_id: Optional[int]


@dataclass(frozen=True)
class Change:
    """One line of the plan. `cell` is the employee's cell (update, unchanged) or a Yalam-only shift."""
    shift: Optional[OurShift]
    site_id: Optional[int] = None
    site_name: str = ""
    emp_uniq_id: Optional[int] = None
    cell: Optional[YalamWeekCell] = None
    # For an add: the post's standard hours, from any of its cells that day
    standard: Optional[Tuple[str, str]] = None
    reason: Optional[str] = None


@dataclass
class ExportPlan:
    adds: List[Change] = field(default_factory=list)
    updates: List[Change] = field(default_factory=list)
    unchanged: List[Change] = field(default_factory=list)
    skipped: List[Change] = field(default_factory=list)
    yalam_only: List[Change] = field(default_factory=list)


def _posts_for(shift: OurShift, links: List[PostLink], site_order: Dict[int, int]) -> List[PostLink]:
    """The posts holding the shift's role: its role links win over its every-role links. In Yalam's order."""
    of_shift = [link for link in links if link.shift_id == shift.shift_id]
    chosen = [link for link in of_shift if link.position_id == shift.position_id]
    if not chosen:
        chosen = [link for link in of_shift if link.position_id is None]
    unique = {link.site_id: link for link in chosen}
    return sorted(unique.values(), key=lambda link: (site_order.get(link.site_id, len(site_order)), link.site_id))


def plan_export(
        shifts: Iterable[OurShift], links: List[PostLink], code_to_uniq: Dict[str, int], cells: List[YalamWeekCell],
) -> ExportPlan:
    """
    Matches our week to Yalam's. First every employee already in a linked post that day keeps their
    cell (unchanged, or an hours update); then the rest are added to free cells, never more than a
    post has free that day.
    """
    plan = ExportPlan()
    site_order: Dict[int, int] = {}
    cells_by_post_day: Dict[Tuple[int, date], List[YalamWeekCell]] = defaultdict(list)
    for cell in cells:
        site_order.setdefault(cell.site_id, len(site_order))
        cells_by_post_day[(cell.site_id, cell.day)].append(cell)
    free = {key: sum(1 for c in post_cells if c.employee_uniq_id is None) for key, post_cells in cells_by_post_day.items()}

    ordered = sorted(shifts, key=lambda s: (s.day, s.start or "", s.shift_id, s.employee_name, s.employee_id))
    claimed: Set[Tuple[int, int, date]] = set()  # (site, slot, day) cells matched to one of our shifts
    waiting: List[Tuple[OurShift, int, List[PostLink]]] = []

    for shift in ordered:
        posts = _posts_for(shift, links, site_order)
        uniq = code_to_uniq.get(shift.yalam_code) if shift.yalam_code else None
        reason = (
            "not_linked" if not posts
            else "no_yalam_code" if not shift.yalam_code
            else "not_in_yalam_unit" if uniq is None
            else "invalid_hours" if shift.start is None or shift.end is None
            else None
        )
        if reason:
            plan.skipped.append(Change(shift, reason=reason))
            continue

        match = next((
            (post, cell) for post in posts for cell in cells_by_post_day.get((post.site_id, shift.day), [])
            if cell.employee_uniq_id == uniq and (cell.site_id, cell.slot, cell.day) not in claimed
        ), None)
        if match is None:
            waiting.append((shift, uniq, posts))
            continue
        post, cell = match
        claimed.add((cell.site_id, cell.slot, cell.day))
        change = Change(shift, post.site_id, post.site_name, uniq, cell=cell)
        if (cell.start, cell.end) == (shift.start, shift.end):
            plan.unchanged.append(change)
        else:
            plan.updates.append(change)

    for shift, uniq, posts in waiting:
        staffed = [post for post in posts if cells_by_post_day.get((post.site_id, shift.day))]
        post = next((p for p in staffed if free[(p.site_id, shift.day)] > 0), None)
        if post is None:
            plan.skipped.append(Change(shift, reason="no_free_slot" if staffed else "no_cell_that_day"))
            continue
        free[(post.site_id, shift.day)] -= 1
        any_cell = cells_by_post_day[(post.site_id, shift.day)][0]
        plan.adds.append(Change(
            shift, post.site_id, post.site_name, uniq, standard=(any_cell.standard_start, any_cell.standard_end),
        ))

    linked_sites = {link.site_id: link.site_name for link in links}
    for cell in cells:
        if (cell.site_id in linked_sites and cell.employee_uniq_id is not None
                and (cell.site_id, cell.slot, cell.day) not in claimed):
            plan.yalam_only.append(Change(None, cell.site_id, cell.site_name, cell.employee_uniq_id, cell=cell))
    return plan


def linked_post_count(links: Iterable[PostLink], cells: Iterable[YalamWeekCell]) -> int:
    """
    How many posts of the unit's week have a link. A location may span several Yalam units, and its
    links of the other units don't count.
    """
    return len({link.site_id for link in links} & {cell.site_id for cell in cells})


def suggest_shift(post_hours: Tuple[str, str], shift_hours: Iterable[Tuple[int, str, str]]) -> Optional[int]:
    """
    The one shift (id, start_time, end_time) with exactly the post's standard hours, or None when none
    or several have them.
    """
    matches = []
    for shift_id, start, end in shift_hours:
        try:
            if (shift_timing.normalize_clock(start), shift_timing.normalize_clock(end)) == post_hours:
                matches.append(shift_id)
        except ValueError:
            continue
    return matches[0] if len(matches) == 1 else None


# ---------- Reading our side ----------

def _clock(minutes: int) -> str:
    minutes %= _MINUTES_PER_DAY
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _employee_name(employee: Employee) -> str:
    user = employee.user
    return f"{user.first_name} {user.last_name}".strip() if user else f"#{employee.id}"


def _load_week(db: Session, location_id: int, start_of_week: date) -> List[OurShift]:
    """The week's saved assignments of the location, as plain data (it outlives the transaction)."""
    assignments = db.execute(
        select(Assignment)
        .options(
            joinedload(Assignment.employee).joinedload(Employee.user),
            joinedload(Assignment.shift_def),
        )
        .where(
            Assignment.location_id == location_id,
            Assignment.date >= start_of_week,
            Assignment.date <= start_of_week + timedelta(days=6),
        )
    ).scalars().unique().all()

    shifts = []
    for a in assignments:
        timing = shift_timing.try_timing(a.shift_def)
        start = end = None
        day = a.date
        if timing is not None:
            span_start, span_end = shift_timing.placement_span(timing, a.start_time, a.end_time)
            # A shift that starts after midnight (the night after its day) is on the next date in Yalam
            day = a.date + timedelta(days=span_start // _MINUTES_PER_DAY)
            start, end = _clock(span_start), _clock(span_end)
        shifts.append(OurShift(
            employee_id=a.employee_id,
            employee_name=_employee_name(a.employee),
            yalam_code=(a.employee.yalam_id or "").strip() or None,
            shift_id=a.shift_id,
            position_id=a.position_id,
            day=day,
            start=start,
            end=end,
        ))
    return shifts


def _load_links(db: Session, location_id: int) -> List[YalamPostLink]:
    return list(db.execute(
        select(YalamPostLink).where(YalamPostLink.location_id == location_id).order_by(YalamPostLink.id)
    ).scalars())


def _as_post_links(rows: Iterable[YalamPostLink]) -> List[PostLink]:
    return [PostLink(r.yalam_site_id, r.yalam_site_name, r.shift_id, r.position_id) for r in rows]


# ---------- Links ----------

class InvalidLink(ValueError):
    """A link names a shift or role that isn't the location's."""


def get_links(db: Session, location: Location) -> List[YalamPostLink]:
    """The location's post links."""
    return _load_links(db, location.id)


def save_links(db: Session, location: Location, items: List[schemas.YalamPostLinkItem]) -> List[YalamPostLink]:
    """
    Makes the location's post links exactly `items` (Smart Sync: rows not listed are deleted, new ones
    inserted, kept ones keep their id). Refuses a shift or role of another location. Flushes.
    """
    shift_ids = set(db.execute(
        select(ShiftDefinition.id).where(ShiftDefinition.location_id == location.id)
    ).scalars())
    position_ids = set(db.execute(select(Position.id).where(Position.location_id == location.id)).scalars())
    for item in items:
        if item.shift_id not in shift_ids or (item.position_id is not None and item.position_id not in position_ids):
            # The page offers only the location's own shifts and roles
            raise InvalidLink(f"Shift {item.shift_id} or role {item.position_id} is not in this location")

    desired = {(i.yalam_site_id, i.shift_id, i.position_id): i.yalam_site_name.strip() for i in items}
    existing = {(r.yalam_site_id, r.shift_id, r.position_id): r for r in _load_links(db, location.id)}

    stale = [r.id for key, r in existing.items() if key not in desired]
    if stale:
        db.execute(delete(YalamPostLink).where(YalamPostLink.id.in_(stale)))
    for key, name in desired.items():
        row = existing.get(key)
        if row is None:
            site_id, shift_id, position_id = key
            db.add(YalamPostLink(
                location_id=location.id, yalam_site_id=site_id, yalam_site_name=name,
                shift_id=shift_id, position_id=position_id,
            ))
        else:
            row.yalam_site_name = name
    db.flush()
    db.expire_all()
    return _load_links(db, location.id)


# ---------- Talking to Yalam ----------

def list_posts(db: Session, user: User, location: Location, start_of_week: date) -> List[schemas.YalamPostResponse]:
    """Signs in and lists the posts of the location's Yalam unit for the week, with a suggested shift each."""
    start_of_week = default_constraints_service.week_start_of(start_of_week)
    unit = constraints_sync_service.require_yalam_unit(location)
    account, password = constraints_sync_service.require_account(db, user, ConstraintSource.YALAM)
    shifts = list(db.execute(
        select(ShiftDefinition).where(ShiftDefinition.location_id == location.id)
    ).scalars())
    shift_hours = [(s.id, s.start_time, s.end_time) for s in shifts]

    with constraints_sync_service.yalam_session(db, user, account.username, password) as yalam:
        cells = yalam.fetch_week(unit, start_of_week)

    by_site: Dict[int, List[YalamWeekCell]] = defaultdict(list)
    for cell in cells:
        by_site[cell.site_id].append(cell)
    posts = []
    for site_id, site_cells in by_site.items():
        first = site_cells[0]
        per_day: Dict[date, int] = defaultdict(int)
        for cell in site_cells:
            per_day[cell.day] += 1
        posts.append(schemas.YalamPostResponse(
            site_id=site_id,
            name=first.site_name,
            standard_start=first.standard_start,
            standard_end=first.standard_end,
            slots=max(per_day.values()),
            days=sorted(per_day),
            suggested_shift_id=suggest_shift((first.standard_start, first.standard_end), shift_hours),
        ))
    return posts


def export_week(
        db: Session, user: User, location: Location, start_of_week: date, apply: bool,
) -> schemas.YalamExportResult:
    """
    Works out the week's export to Yalam and, with apply, saves it there one shift at a time:
    Yalam's exception check first (an absent employee is skipped, a double shift is saved with a
    warning), then the save. One failed save doesn't stop the others, unless Yalam ended the session: then
    the rest are reported as failed too, next to what was already saved. Flushes; the caller commits.
    """
    start_of_week = default_constraints_service.week_start_of(start_of_week)
    unit = constraints_sync_service.require_yalam_unit(location)
    account, password = constraints_sync_service.require_account(db, user, ConstraintSource.YALAM)
    location_id = location.id
    shifts = _load_week(db, location_id, start_of_week)
    links = _as_post_links(_load_links(db, location_id))

    failed: List[Change] = []
    warnings: List[Tuple[Change, str]] = []
    absent: List[Tuple[Change, str]] = []
    with constraints_sync_service.yalam_session(db, user, account.username, password) as yalam:
        overview = yalam.fetch_constraints(unit, start_of_week)
        cells = yalam.fetch_week(unit, start_of_week)
        code_to_uniq = _code_to_uniq(overview)
        plan = plan_export(shifts, links, code_to_uniq, cells)

        if apply:
            saved_adds, saved_updates = [], []
            changes = [(c, True) for c in plan.adds] + [(c, False) for c in plan.updates]
            for i, (change, is_add) in enumerate(changes):
                try:
                    outcome, desc = _save(yalam, change, is_add)
                except AppError as e:
                    logger.warning(f"The Yalam session ended during an export: {e.code.value}")
                    failed.extend(c for c, _ in changes[i:])
                    break
                if outcome == "absent":
                    absent.append((change, desc))
                    continue
                if outcome == "failed":
                    failed.append(change)
                    continue
                (saved_adds if is_add else saved_updates).append(change)
                if desc:
                    warnings.append((change, desc))
            plan.adds, plan.updates = saved_adds, saved_updates
            logger.info(
                f"Exported week {start_of_week} of location {location_id} to Yalam for user {user.id}: "
                f"{len(saved_adds)} added, {len(saved_updates)} updated, {len(failed)} failed"
            )

    if apply:
        # Read again: the account may have been disconnected while Yalam answered
        account = constraints_sync_service.get_account(db, user, ConstraintSource.YALAM)
        if account is not None:
            account.last_synced_at = datetime.now(timezone.utc)
        db.flush()

    # Our employee behind a Yalam-only shift, when we know them
    ours_by_uniq = {code_to_uniq[s.yalam_code]: s for s in shifts if s.yalam_code in code_to_uniq}
    return schemas.YalamExportResult(
        linked_posts=linked_post_count(links, cells),
        start_of_week=start_of_week,
        applied=apply,
        added=[_item(c) for c in plan.adds],
        updated=[_item(c) for c in plan.updates],
        unchanged=[_item(c) for c in plan.unchanged],
        skipped=[_item(c) for c in plan.skipped] + [_item(c, reason="absent", detail=d) for c, d in absent],
        yalam_only=[_item(c, ours=ours_by_uniq.get(c.emp_uniq_id)) for c in plan.yalam_only],
        failed=[_item(c) for c in failed],
        warnings=[_item(c, detail=d) for c, d in warnings],
    )


def _code_to_uniq(overview: List[dict]) -> Dict[str, int]:
    """Yalam employee code -> EmpUniqID, from the constraints overview (which lists both)."""
    result = {}
    for row in overview:
        code, uniq = row.get("Code"), row.get("EmpUniqID")
        try:
            if code is not None and uniq is not None:
                result[str(code).strip()] = int(uniq)
        except (TypeError, ValueError):
            continue
    return result


def _save(yalam: YalamClient, change: Change, is_add: bool) -> Tuple[str, str]:
    """
    Checks and saves one change. Returns ("saved", warning text or ""), ("absent", Yalam's text) or
    ("failed", "") when Yalam refused the shift. Raises only when the session is over and can't be renewed,
    e.g. because a new sign-in needs an SMS code: no other shift can be saved then.
    """
    shift = change.shift
    uid = 0 if is_add else change.cell.unique_id
    standard_start, standard_end = change.standard if is_add else (change.cell.standard_start, change.cell.standard_end)
    args = dict(
        uid=uid, site_id=change.site_id, emp_uniq_id=change.emp_uniq_id, day=shift.day,
        start=shift.start, end=shift.end, standard_start=standard_start, standard_end=standard_end,
    )
    try:
        check = yalam.check_exceptions(**args)
        if check.absence_warn:
            return "absent", check.description
        yalam.save_shift(**args)
    except AppError as e:
        if e.code != ErrorCode.EXTERNAL_PUSH_FAILED:
            raise
        logger.warning(f"Yalam refused a shift of employee {shift.employee_id} on {shift.day}: {e.code.value}")
        return "failed", ""
    return "saved", check.description if check.workday_warn else ""


def _item(
        change: Change, reason: Optional[str] = None, detail: str = "", ours: Optional[OurShift] = None,
) -> schemas.YalamExportItem:
    shift, cell = change.shift, change.cell
    if shift is None:
        # A shift only in Yalam; `ours` is any of our shifts of the same employee, for their id and name
        return schemas.YalamExportItem(
            employee_id=ours.employee_id if ours else None,
            employee_name=ours.employee_name if ours else cell.employee_name,
            date=cell.day,
            yalam_site_id=cell.site_id,
            yalam_site_name=cell.site_name,
            start=cell.start,
            end=cell.end,
        )
    return schemas.YalamExportItem(
        employee_id=shift.employee_id,
        employee_name=shift.employee_name,
        date=shift.day,
        shift_id=shift.shift_id,
        yalam_site_id=change.site_id,
        yalam_site_name=change.site_name,
        start=shift.start or "",
        end=shift.end or "",
        yalam_start=cell.start if cell else None,
        yalam_end=cell.end if cell else None,
        reason=reason or change.reason,
        detail=detail,
    )
