"""
Long shifts (12 hours) that cover a slot nobody takes: someone in the shift before it stays late and
someone in the shift after it comes early, so the day needs 2 people in a role instead of 3.

Which shifts can cover which comes from the hours only (shift_timing.long_covers). Always a full
pair: both work the covered slot's role, each in their own shift, and each card covers one slot.
"""
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Tuple

from ortools.sat.python import cp_model

from app.core import shift_timing
from app.core.shift_timing import LongCover, ShiftTiming
from app.engine.inputs import FreezeInput

# (employee_id, day_idx, shift_id)
Card = Tuple[int, int, int]
# (start, end) in minutes after 00:00 of the card's day
Span = Tuple[int, int]


@dataclass(frozen=True)
class EngineLongCover:
    """One slot of `shift_id` that stays empty because two long cards of its day and role cover it."""
    shift_id: int
    position_id: int
    day_idx: int
    # The one who stays late, then the one who comes early
    first: Card
    last: Card


def rest_between(day_a: int, span_a: Span, day_b: int, span_b: Span) -> int:
    """Minutes between two cards, whichever comes first (negative when they overlap)."""
    offset = (day_b - day_a) * shift_timing.MINUTES_PER_DAY
    return max(offset + span_b[0] - span_a[1], span_a[0] - offset - span_b[1])


def frozen_spans(freeze: FreezeInput, timings: Dict[int, ShiftTiming]) -> Dict[Card, Span]:
    """The hours each frozen card really has: its own where they are edited, else its shift's."""
    return {
        key: shift_timing.placement_span(timings[a.shift_id], a.start_time, a.end_time)
        for key, a in freeze.frozen_board.items() if a.shift_id in timings
    }


def _stays_late(span: Span, own: ShiftTiming, covered: ShiftTiming) -> bool:
    """True when a card of shift `own` with these hours runs from before `covered` into it."""
    return shift_timing.can_open_cover(own, covered) and span[0] <= covered.start and span[1] > own.end


def _comes_early(span: Span, own: ShiftTiming, covered: ShiftTiming) -> bool:
    """True when a card of shift `own` with these hours starts early, in `covered`, and runs past its end."""
    return shift_timing.can_close_cover(own, covered) and span[1] >= covered.end and span[0] < own.start


def frozen_covers(
    freeze: FreezeInput, timings: Dict[int, ShiftTiming], demand: Dict[Tuple[int, int, int], int],
) -> List[EngineLongCover]:
    """
    The slots two frozen cards already cover by their edited hours: the first ends no earlier than
    the second starts. Nobody has to be put there, whether or not the run may use long shifts.
    The web board marks a slot as covered by the same rule (longShiftCover.ts); keep them the same.
    """
    spans = frozen_spans(freeze, timings)
    # (day_idx, position_id) -> its frozen cards
    cards: Dict[Tuple[int, int], List[Card]] = {}
    filled: Counter = Counter()
    for key, position_id in sorted(freeze.cards.items()):
        _, d, s = key
        filled[(s, d, position_id)] += 1
        if key in spans:
            cards.setdefault((d, position_id), []).append(key)

    covers: List[EngineLongCover] = []
    used = set()
    by_start = sorted(
        (cell for cell, required in demand.items() if required > 0 and cell[0] in timings),
        key=lambda cell: (cell[1], timings[cell[0]].start, cell[0], cell[2]),
    )
    for s, d, p in by_start:
        need = demand[(s, d, p)] - filled[(s, d, p)]
        group = [key for key in cards.get((d, p), []) if key not in used]
        firsts = sorted(
            (key for key in group if _stays_late(spans[key], timings[key[2]], timings[s])),
            key=lambda key: (spans[key][1], key),
        )
        lasts = sorted(
            (key for key in group if _comes_early(spans[key], timings[key[2]], timings[s])),
            key=lambda key: (spans[key][0], key),
        )
        for first in firsts:
            if need <= 0:
                break
            last = next(
                (key for key in lasts
                 if key not in used and key[0] != first[0] and spans[key][0] <= spans[first][1]),
                None,
            )
            if last is None:
                continue
            used.update((first, last))
            covers.append(EngineLongCover(shift_id=s, position_id=p, day_idx=d, first=first, last=last))
            need -= 1
    return covers


@dataclass
class _CoverGroup:
    """One way to cover one (day, role) slot: who can be on each side, as (card, variable)."""
    cover: LongCover
    day_idx: int
    position_id: int
    first: List[Tuple[Card, cp_model.IntVar]] = field(default_factory=list)
    last: List[Tuple[Card, cp_model.IntVar]] = field(default_factory=list)


class LongShiftModel:
    """
    The long cards a run may make, on top of the role variables of CoverageModel.

    A variable per (card, cover, side) says the card is worked long on that side of the cover. It
    exists only where the employee agreed to a long shift (long_cells) and could work that shift in
    a role the covered slot needs. For each cover, day and role the two sides are equal, and that
    number of slots needs nobody. Every card is long at most once.

    A frozen card keeps its hours: it is never made long, but one that is long already can be one
    side of a pair, with no mark needed. A frozen row or day isn't covered: its empty slots stay empty.

    Nothing here is forced, so long cards can't make a run infeasible.
    """

    def __init__(
        self,
        model: cp_model.CpModel,
        role_vars: Dict[Tuple[int, int, int, int], cp_model.IntVar],
        timings: Dict[int, ShiftTiming],
        demand: Dict[Tuple[int, int, int], int],
        long_cells: Iterable[Card],
        freeze: FreezeInput,
        already_covering: Iterable[Card] = (),
    ):
        """
        :param long_cells: the cards their employee agreed to work long
        :param already_covering: the frozen cards that cover a frozen slot (frozen_covers)
        """
        self.model = model
        self.timings = timings
        self.freeze = freeze
        self.spans = frozen_spans(freeze, timings)
        # The cards this run may make long: card -> hours -> the variables that give it these hours
        self.new_cards: Dict[Card, Dict[Span, List[cp_model.IntVar]]] = {}
        self._groups: List[_CoverGroup] = []
        frozen_halves: Dict[Card, List[cp_model.IntVar]] = {}
        already_covering = set(already_covering)

        # (day_idx, shift_id, position_id) -> the employees who agreed and could be there
        open_cards: Dict[Tuple[int, int, int], List[int]] = {}
        long_cells = set(long_cells)
        for e, d, s, p in role_vars:
            if (e, d, s) in long_cells and (e, d, s) not in freeze.cards:
                open_cards.setdefault((d, s, p), []).append(e)
        frozen_cards: Dict[Tuple[int, int, int], List[Card]] = {}
        for key, p in freeze.cards.items():
            if key in self.spans and key not in already_covering:
                frozen_cards.setdefault((key[1], key[2], p), []).append(key)

        covers = shift_timing.long_covers(timings.values()) if open_cards else []
        for index, cover in enumerate(covers):
            for (s, d, p), required in sorted(demand.items()):
                if s != cover.covered_id or required <= 0 or d in freeze.days or (s, p) in freeze.rows:
                    continue
                group = _CoverGroup(cover, d, p)
                covered, handover = timings[s], cover.last_span[0]
                sides = (
                    ('first', cover.first_id, group.first,
                     lambda span, own: _stays_late(span, own, covered) and span[1] >= handover),
                    ('last', cover.last_id, group.last,
                     lambda span, own: _comes_early(span, own, covered) and span[0] <= handover),
                )
                candidates = [
                    (
                        sorted((e, d, shift_id) for e in open_cards.get((d, shift_id, p), [])),
                        sorted(
                            key for key in frozen_cards.get((d, shift_id, p), [])
                            if fits(self.spans[key], timings[shift_id])
                        ),
                    )
                    for _, shift_id, _, fits in sides
                ]
                if any(not fresh and not frozen for fresh, frozen in candidates):
                    continue  # Nobody for one of the sides
                for (side, shift_id, members, _), (fresh, frozen) in zip(sides, candidates):
                    span = cover.first_span if side == 'first' else cover.last_span
                    for key in fresh:
                        var = model.NewBoolVar(f'long_e{key[0]}_d{d}_s{shift_id}_p{p}_c{index}_{side}')
                        model.Add(var <= role_vars[(*key, p)])
                        self.new_cards.setdefault(key, {}).setdefault(span, []).append(var)
                        members.append((key, var))
                    for key in frozen:
                        var = model.NewBoolVar(f'long_half_e{key[0]}_d{d}_s{shift_id}_p{p}_c{index}_{side}')
                        frozen_halves.setdefault(key, []).append(var)
                        members.append((key, var))
                model.Add(sum(var for _, var in group.first) == sum(var for _, var in group.last))
                self._groups.append(group)

        for variables in frozen_halves.values():
            model.Add(sum(variables) <= 1)
        # One long card a day: two would always meet at the handover
        by_day: Dict[Tuple[int, int], List[cp_model.IntVar]] = {}
        for (e, d, _), by_span in self.new_cards.items():
            by_day.setdefault((e, d), []).extend(var for variables in by_span.values() for var in variables)
        for variables in by_day.values():
            model.Add(sum(variables) <= 1)
        # The most cards a solution can make long
        self.most_cards = len(by_day)

    def covered(self) -> Dict[Tuple[int, int, int], cp_model.LinearExpr]:
        """(shift_id, day_idx, position_id) -> how many of its slots long pairs cover."""
        by_slot: Dict[Tuple[int, int, int], List[cp_model.IntVar]] = {}
        for group in self._groups:
            slot = (group.cover.covered_id, group.day_idx, group.position_id)
            by_slot.setdefault(slot, []).extend(var for _, var in group.first)
        return {slot: sum(variables) for slot, variables in by_slot.items()}

    def total_cards(self) -> cp_model.LinearExpr:
        """How many cards are made long."""
        return sum(var for by_span in self.new_cards.values() for variables in by_span.values() for var in variables)

    def add_rest_rules(self, shift_vars: Dict[Card, cp_model.IntVar], employee_states: Dict[int, object]) -> None:
        """
        A card isn't made long where its long hours leave less than MIN_REST to another shift of the
        employee, or to their last shift of the previous week. The long hours always give way, so
        must_work marks and frozen cards are kept.
        """
        employee_ids = {card[0] for card in self.new_cards}
        by_employee: Dict[int, List[Tuple[int, int]]] = {}
        for e, d, s in shift_vars:
            if e in employee_ids:
                by_employee.setdefault(e, []).append((d, s))
        for (e, d, s), by_span in self.new_cards.items():
            last_shift_end = getattr(employee_states.get(e), 'last_shift_end', None)
            for span, variables in by_span.items():
                is_long = sum(variables)
                if last_shift_end is not None:
                    rest = d * shift_timing.MINUTES_PER_DAY + span[0] - last_shift_end
                    if rest < shift_timing.MIN_REST:
                        self.model.Add(is_long == 0)
                        continue
                for other_day, other in by_employee[e]:
                    if (other_day, other) == (d, s):
                        continue
                    timing = self.timings[other]
                    other_span = self.spans.get((e, other_day, other), (timing.start, timing.end))
                    if rest_between(d, span, other_day, other_span) < shift_timing.MIN_REST:
                        self.model.Add(is_long + shift_vars[(e, other_day, other)] <= 1)

    def extract_hours(self, solver: cp_model.CpSolver) -> Dict[Card, Tuple[str, str]]:
        """The cards the solution makes long, with their HH:MM hours."""
        return {
            card: (shift_timing.format_clock(span[0]), shift_timing.format_clock(span[1]))
            for card, by_span in self.new_cards.items()
            for span, variables in by_span.items()
            if any(solver.Value(var) for var in variables)
        }

    def extract_covers(self, solver: cp_model.CpSolver) -> List[EngineLongCover]:
        """The slots the solution covers with long cards, one per slot."""
        covers = []
        for group in self._groups:
            firsts, lasts = (
                sorted(card for card, var in side if solver.Value(var)) for side in (group.first, group.last)
            )
            covers.extend(
                EngineLongCover(
                    shift_id=group.cover.covered_id, position_id=group.position_id, day_idx=group.day_idx,
                    first=first, last=last,
                )
                for first, last in zip(firsts, lasts)
            )
        return covers
