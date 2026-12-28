# app/engine/inputs.py
"""
Typed inputs of the engine. Services build them from ORM rows; this module imports nothing but
app.core.enums, so the engine stays free of the DB and HTTP layers.
"""
from dataclasses import dataclass
from functools import cached_property
from typing import Dict, FrozenSet, Optional, Tuple

from app.core.enums import ConstraintType, WorkStreakScope


@dataclass(frozen=True)
class WeeklyConstraintInput:
    """
    One mark on the constraints board: on day_idx the employee cannot work / must work / prefers
    to work one of shift_ids, the shifts of one constraints-board row.
    """
    employee_id: int
    day_idx: int
    shift_ids: Tuple[int, ...]
    type: ConstraintType


@dataclass(frozen=True)
class LocationRulesInput:
    """
    The location's hard scheduling rules (LocationRules). Each default is the engine's behaviour
    before the rule existed. The solver and the schedule checker must get the same instance.
    """
    # ROLLING: the MAX_WORK_STREAK limit carries over the trailing streak of the previous week;
    # WEEK: it counts only the scheduled week's days
    work_streak_scope: WorkStreakScope = WorkStreakScope.ROLLING
    # At most MAX_WEEKEND_STREAK weekends in a row (shift_timing.is_weekend_shift), counting the
    # previous weekends (EmployeeHistoricalState.weekend_streak)
    limit_weekend_streak: bool = False

    @property
    def streak_counts_history(self) -> bool:
        """True when the previous week's trailing streak counts toward the work-streak limit."""
        return self.work_streak_scope == WorkStreakScope.ROLLING


@dataclass(frozen=True)
class EngineAssignment:
    """
    One card on the board: the employee fills this role in this shift on day_idx. start_time / end_time
    are the card's own HH:MM hours, None for the shift's: a frozen card brings (and keeps) its own, and
    the engine sets them on the cards it makes long.
    """
    employee_id: int
    shift_id: int
    position_id: int
    day_idx: int
    start_time: Optional[str] = None
    end_time: Optional[str] = None


@dataclass(frozen=True)
class FreezeInput:
    """
    The parts of the board a run leaves as they are: whole rows, whole days and whole employees.
    Nobody enters or leaves a frozen cell, so its empty slots stay empty. A single frozen card only
    stays where it is: the rest of its cell is open. The default freezes nothing.
    """
    # The whole current board; only its frozen cards are read
    board: Tuple[EngineAssignment, ...] = ()
    # (shift_id, position_id)
    rows: FrozenSet[Tuple[int, int]] = frozenset()
    days: FrozenSet[int] = frozenset()
    employee_ids: FrozenSet[int] = frozenset()
    # Cards frozen on their own: (employee_id, day_idx, shift_id). One that isn't on the board is ignored
    single_cards: FrozenSet[Tuple[int, int, int]] = frozenset()

    def is_closed(self, employee_id: int, day_idx: int, shift_id: int, position_id: int) -> bool:
        """
        True when a frozen row, day or employee keeps the run from changing whether the employee
        fills this role here. Single frozen cards close nothing; `cards` has them.
        """
        return day_idx in self.days or employee_id in self.employee_ids or (shift_id, position_id) in self.rows

    @cached_property
    def cards(self) -> Dict[Tuple[int, int, int], int]:
        """The frozen cards: (employee_id, day_idx, shift_id) -> position_id."""
        return {key: a.position_id for key, a in self.frozen_board.items()}

    @cached_property
    def frozen_board(self) -> Dict[Tuple[int, int, int], EngineAssignment]:
        """The frozen cards as they are on the board, own hours included: (employee_id, day_idx, shift_id) -> card."""
        return {
            (a.employee_id, a.day_idx, a.shift_id): a
            for a in self.board
            if (a.employee_id, a.day_idx, a.shift_id) in self.single_cards
            or self.is_closed(a.employee_id, a.day_idx, a.shift_id, a.position_id)
        }
