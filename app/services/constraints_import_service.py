import logging
from datetime import date, timedelta
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from typing import Dict, List, Optional, Tuple

from app.core import shift_timing
from app.core.models import Employee, WeeklyConstraint, ShiftDefinition
from app.core.enums import ConstraintType, ConstraintSource, ErrorCode, ShiftCategory
from app.core.errors import AppError
from app.services import default_constraints_service

from app.parsers.yalam_parser import parse_yalam_html, parse_yalam_html_names
from app.parsers.mishmarot_parser import parse_mishmarot_html, parse_mishmarot_names, parse_mishmarot_notes
from app.parsers.source_detection import detect_source


# ===== Initialize the logger for this specific module  ======
logger = logging.getLogger(__name__)
# =============================================================

# The parsers give one shift slot per day. A slot covers every shift of its category,
# since a location may have several (e.g. two morning shifts), and so every constraints-board row
# (group) that holds one of them.
SLOT_CATEGORIES = {0: ShiftCategory.MORNING, 1: ShiftCategory.EVENING, 2: ShiftCategory.NIGHT}


def _apply_constraints_to_db(
        db: Session,
        valid_constraints: Dict[int, List[tuple]],
        start_of_week: date,
        location_id: int,
        notes: Optional[Dict[int, Optional[str]]] = None
) -> None:
    """
    Writes the import (flushes; the caller commits):
    1. Maps each (day index, shift slot, constraint type) to a date and to every group (board row)
       holding a shift of the slot's category.
    2. Deletes existing constraints for the specific week and employees, on this location's board.
    3. Inserts the new constraints. When a group gets two types on one date (it mixes categories),
       cannot-work wins.
    4. Marks the week submitted for every employee in the file; if notes were provided, sets the
       weekly notes of those employees for the week (an empty note clears it).
    """
    if not valid_constraints:
        return

    # 1. Fetch shift definitions for the given location, grouped by category (read from their hours)
    shifts = db.execute(select(ShiftDefinition).where(ShiftDefinition.location_id == location_id)).scalars().all()

    if not shifts:
        raise AppError(
            ErrorCode.IMPORT_NO_SHIFT_DEFINITIONS,
            f"No shift definitions found for location {location_id}",
            status_code=409,
        )

    try:
        timings = shift_timing.build_timings(shifts)
    except shift_timing.InvalidShiftHours as e:
        raise AppError(
            ErrorCode.SHIFT_INVALID_HOURS,
            f"Shift {e.shift_id} has invalid hours; set an HH:MM start and end time that differ",
            status_code=409,
            params={"shift_id": e.shift_id, "shift_name": e.shift_name},
        ) from e
    # A group that mixes categories (e.g. a morning and an evening merged) is blocked by either slot
    group_of_shift = {s.id: s.constraint_group_id for s in shifts}
    groups_by_category: Dict[ShiftCategory, List[int]] = {category: [] for category in ShiftCategory}
    for timing in sorted(timings.values(), key=lambda t: (t.start, t.shift_id)):
        group_id = group_of_shift[timing.shift_id]
        if group_id not in groups_by_category[timing.category]:
            groups_by_category[timing.category].append(group_id)

    employee_ids = list(valid_constraints.keys())
    end_of_week = start_of_week + timedelta(days=6)

    # 2. Delete existing constraints ONLY for the current week, the employees in the file and
    # this location's board (rows kept as history in a group without shifts stay)
    db.execute(
        delete(WeeklyConstraint).where(
            WeeklyConstraint.employee_id.in_(employee_ids),
            WeeklyConstraint.date >= start_of_week,
            WeeklyConstraint.date <= end_of_week,
            WeeklyConstraint.group_id.in_(set(group_of_shift.values())),
        )
    )

    # 3. Prepare new constraints for Bulk Insert, one per (employee, group, date)
    types_by_key: Dict[tuple, ConstraintType] = {}
    skipped_slots = 0
    for emp_id, constraints_list in valid_constraints.items():
        for entry in constraints_list:
            # Mishmarot gives (day, slot), always cannot-work; Yalam adds the type as a third item
            day_index, shift_slot = entry[0], entry[1]
            constraint_type = entry[2] if len(entry) > 2 else ConstraintType.CANNOT_WORK

            # Unknown slots from external systems, or a category this location has no shift for
            target_group_ids = groups_by_category.get(SLOT_CATEGORIES.get(shift_slot), [])
            if not target_group_ids:
                skipped_slots += 1
                continue

            target_date = start_of_week + timedelta(days=day_index)
            for target_group_id in target_group_ids:
                key = (emp_id, target_group_id, target_date)
                if types_by_key.get(key) != ConstraintType.CANNOT_WORK:
                    types_by_key[key] = constraint_type

    new_constraints = [
        WeeklyConstraint(employee_id=emp_id, group_id=group_id, date=target_date, constraint_type=constraint_type)
        for (emp_id, group_id, target_date), constraint_type in types_by_key.items()
    ]

    if skipped_slots:
        logger.info(
            f"Skipped {skipped_slots} imported constraints for location {location_id}: "
            f"no shift of their category (or an unknown shift slot)"
        )

    # 4. Bulk insert the new constraints
    if new_constraints:
        db.bulk_save_objects(new_constraints)

    # 5. The week is submitted for every employee in the file (it stops using their defaults).
    # Mishmarot also mirrors the weekly notes: each employee's note is set, or cleared when empty.
    notes = notes or {}
    default_constraints_service.mark_submitted(db, set(employee_ids) - set(notes), start_of_week)
    for emp_id, note in notes.items():
        default_constraints_service.mark_submitted(db, [emp_id], start_of_week, note=note or None)

    # Flush only: the endpoint commits. On a failure nothing is committed, and the request's
    # session is closed (rolled back) by get_db.
    db.flush()


# Exports are usually Windows-1255, not UTF-8; tried in this order
_HTML_ENCODINGS = ('utf-8-sig', 'utf-8', 'windows-1255', 'iso-8859-8')


def decode_html_bytes(content: bytes) -> str:
    """Decodes a raw constraints export, falling back through the encodings the external systems use."""
    for encoding in _HTML_ENCODINGS:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise AppError(
        ErrorCode.IMPORT_UNSUPPORTED_ENCODING,
        "Failed to decode file. Unsupported text encoding.",
        status_code=400,
    )


def process_external_constraints(
        db: Session,
        html_content: str,
        source: Optional[ConstraintSource],
        start_of_week: date,
        location_id: int
) -> dict:
    """
    Routes the HTML content to the appropriate parser, cross-references
    extracted IDs with the database, and writes the constraints. Flushes; the caller commits.
    With no source, it is detected from the HTML; the result names the source used.
    """
    if source is None:
        source = detect_source(html_content)
        if source is None:
            raise AppError(
                ErrorCode.IMPORT_SOURCE_NOT_DETECTED,
                "Could not tell which system the file was exported from",
                status_code=400,
            )

    # Log the start of the process
    logger.info(
        f"Starting constraints import. Source: {source.value}, Location ID: {location_id}, Week: {start_of_week}")

    # 1. Route to the specific parser based on the external source
    if source not in (ConstraintSource.YALAM, ConstraintSource.MISHMAROT):
        raise AppError(
            ErrorCode.IMPORT_SOURCE_NOT_SUPPORTED,
            f"Parser for source '{source.value}' is not implemented yet.",
        )

    try:
        if source == ConstraintSource.YALAM:
            parsed_data = parse_yalam_html(html_content)
            external_names = parse_yalam_html_names(html_content)
        else:
            parsed_data = parse_mishmarot_html(html_content)
            external_names = parse_mishmarot_names(html_content)

        # Weekly notes are currently only exported by Mishmarot
        parsed_notes = parse_mishmarot_notes(html_content) if source == ConstraintSource.MISHMAROT else None
    except Exception as e:
        # The file isn't the export format we expect (wrong source selected, or a changed export)
        logger.exception(f"Failed to parse {source.value} file for location {location_id}")
        raise AppError(
            ErrorCode.IMPORT_PARSE_FAILED,
            f"Could not parse the file as a {source.value} export",
            params={"source": source.value},
        ) from e

    return import_parsed_constraints(
        db, source, parsed_data, parsed_notes, start_of_week, location_id, external_names
    )


def import_parsed_constraints(
        db: Session,
        source: ConstraintSource,
        parsed_data: Dict[str, List[Tuple]],
        parsed_notes: Optional[Dict[str, Optional[str]]],
        start_of_week: date,
        location_id: int,
        external_names: Optional[Dict[str, str]] = None,
) -> dict:
    """
    Writes constraints already read from an external system (a parsed export, or the Yalam sync):
    matches each external employee ID to an employee of the location and replaces their week.
    `parsed_data` maps external ID -> [(day_index, shift_slot[, constraint_type])]; `parsed_notes`, when
    given, maps external ID -> weekly note; `external_names` maps external ID -> the name the system
    shows, to name the unmatched employees in the result. Flushes; the caller commits. Returns the import result.
    """
    # 2. Fetch external-to-internal ID mapping based on the source
    ext_to_internal_map = {}

    if source == ConstraintSource.YALAM:
        # Fetch only employees in this location who have a yalam_id
        records = db.execute(
            select(Employee.yalam_id, Employee.id).where(
                Employee.location_id == location_id,
                Employee.yalam_id.isnot(None),
            )
        ).all()

        # Create a dictionary: {"111031": 15, "111172": 16}
        ext_to_internal_map = {row.yalam_id: row.id for row in records}

    elif source == ConstraintSource.MISHMAROT:
        # Fetch only employees in this location who have a mishmarot_id
        records = db.execute(
            select(Employee.mishmarot_id, Employee.id).where(
                Employee.location_id == location_id,
                Employee.mishmarot_id.isnot(None),
            )
        ).all()

        ext_to_internal_map = {row.mishmarot_id: row.id for row in records}

    valid_constraints = {}
    missing_employees = []

    # 3. Cross-reference parsed external IDs with the mapping
    for ext_id, constraints in parsed_data.items():
        if ext_id in ext_to_internal_map:
            # We found the external ID! Get the real internal DB ID.
            internal_id = ext_to_internal_map[ext_id]
            valid_constraints[internal_id] = constraints
        else:
            missing_employees.append(ext_id)

    # Log warning if there are missing employees
    if missing_employees:
        logger.warning(
            f"Found {len(missing_employees)} employees in the {source.value} file that are not mapped in the DB. "
            f"Unmapped External IDs: {missing_employees}. These will be skipped."
        )

    # Map notes to internal IDs (unmapped IDs are already reported in missing_employees)
    valid_notes = None
    if parsed_notes is not None:
        valid_notes = {
            ext_to_internal_map[ext_id]: note
            for ext_id, note in parsed_notes.items()
            if ext_id in ext_to_internal_map
        }

    # 4. Apply the database updates (the caller commits)
    _apply_constraints_to_db(db, valid_constraints, start_of_week, location_id, valid_notes)

    imported_notes_count = sum(1 for note in (valid_notes or {}).values() if note)

    # Log successful completion
    logger.info(
        f"Constraints import finished successfully. Processed {len(valid_constraints)} employees, "
        f"imported {imported_notes_count} weekly notes.")

    return {
        "status": "success",
        "source": source,
        "processed_employees_count": len(valid_constraints),
        "imported_notes_count": imported_notes_count,
        "missing_employees": [
            {"external_id": ext_id, "name": (external_names or {}).get(ext_id)} for ext_id in missing_employees
        ],
    }