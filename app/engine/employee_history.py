from dataclasses import dataclass, field
from typing import Dict, Optional

@dataclass
class EmployeeHistoricalState:
    """
    In-memory representation of an employee's state from the previous week.
    This data is calculated on-the-fly and passed to the Solver.
    """
    employee_id: int
    # Days worked in a row up to the day before the week
    history_streak: int = 0
    # Night shifts worked in a row up to the day before the week (for the nights-in-a-row penalties)
    trailing_nights: int = 0
    # Short rests (less than SHORT_REST) in a row that end at the last shift before the week, e.g. 1
    # after a night then an evening (for the short-rests-in-a-row penalties)
    trailing_short_rests: int = 0
    # When the last shift before the week ended, in minutes from 00:00 of the week's first day
    # (negative = before it); None when there was no shift. The rest rules run from it.
    last_shift_end: Optional[int] = None
    # Weekends in a row with at least one weekend shift, up to the last weekend before the week
    # (capped at MAX_WEEKEND_STREAK; for the location rule limit_weekend_streak)
    weekend_streak: int = 0
    # Weekend shifts worked in the WEEKEND_FAIRNESS_WEEKS weeks before the week (for the weekend_fairness weight)
    weekend_shifts: int = 0
    # position_id -> shifts worked in that role in the 7 days before the week (for the
    # position_fairness weight, which reads them with the employee's current primary role)
    last_week_positions: Dict[int, int] = field(default_factory=dict)
