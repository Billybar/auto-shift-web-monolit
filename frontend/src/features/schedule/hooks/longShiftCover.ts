// Which empty slots two long cards cover: one stays late from the shift before, the other comes
// early to the shift after. The same rule as frozen_covers in app/engine/long_shifts.py; keep them the same.
import { cardSpan, shiftSpan } from '@/lib/shiftHours';
import type { Span } from '@/lib/shiftHours';
import type { Assignment, ShiftDayDemand, ShiftDefinition } from '@/types';
import { groupByCell } from './scheduleGridRows';

// How far shifts may overlap (handover time), like LONG_SHIFT_TOLERANCE in the backend
const TOLERANCE = 60;

/** Who works long, and from when to when (HH:MM). */
export interface CoveringCard {
    employeeId: number;
    startTime: string;
    endTime: string;
}

/** The two cards that cover one slot: who stays late, then who comes early. */
export type LongShiftPair = [first: CoveringCard, last: CoveringCard];

interface Card extends CoveringCard {
    own: Span;
    span: Span;
}

const staysLate = ({ own, span }: Card, covered: Span) =>
    own.start < covered.start && own.end <= covered.start + TOLERANCE
    && span.start <= covered.start && span.end > own.end;

const comesEarly = ({ own, span }: Card, covered: Span) =>
    own.start > covered.start && own.start >= covered.end - TOLERANCE
    && span.end >= covered.end && span.start < own.start;

/**
 * The pairs that cover the empty slots of each cell, by demandKey: both cards of the cell's day and role,
 * the first ending no earlier than the second starts. A card covers one slot, and a cell has at most as
 * many pairs as empty slots. Works for hours edited by hand as well as for auto-assign's.
 */
export function findLongShiftCovers(
    shifts: ShiftDefinition[],
    demandMap: Record<string, ShiftDayDemand>,
    assignments: Assignment[],
): Record<string, LongShiftPair[]> {
    // Most boards have no edited hours at all
    if (!assignments.some(a => a.start_time || a.end_time)) return {};

    const spans = new Map<number, Span>();
    const shiftsById = new Map(shifts.map(shift => [shift.id, shift]));
    shifts.forEach(shift => {
        const span = shiftSpan(shift);
        if (span) spans.set(shift.id, span);
    });
    const byCell = groupByCell(assignments);
    const cardsByDayAndRole = new Map<string, Card[]>();
    assignments.forEach(assignment => {
        const own = spans.get(assignment.shift_id);
        const shift = shiftsById.get(assignment.shift_id);
        if (!own || !shift) return;
        const key = `${assignment.date}|${assignment.position_id}`;
        const cards = cardsByDayAndRole.get(key) ?? [];
        cards.push({
            employeeId: assignment.employee_id,
            startTime: assignment.start_time || shift.start_time,
            endTime: assignment.end_time || shift.end_time,
            own,
            span: cardSpan(own, assignment),
        });
        cardsByDayAndRole.set(key, cards);
    });

    const covers: Record<string, LongShiftPair[]> = {};
    const used = new Set<Card>();
    const covering = ({ employeeId, startTime, endTime }: Card): CoveringCard => ({ employeeId, startTime, endTime });
    const slots = Object.entries(demandMap)
        .filter(([, cell]) => cell.required_employees > 0 && spans.has(cell.shift_id))
        .sort(([, a], [, b]) => spans.get(a.shift_id)!.start - spans.get(b.shift_id)!.start || a.shift_id - b.shift_id);
    slots.forEach(([key, cell]) => {
        const covered = spans.get(cell.shift_id)!;
        const empty = cell.required_employees - (byCell[key]?.length ?? 0);
        if (empty <= 0) return;
        const free = (cardsByDayAndRole.get(`${cell.date}|${cell.position_id}`) ?? []).filter(card => !used.has(card));
        const firsts = free.filter(c => staysLate(c, covered)).sort((a, b) => a.span.end - b.span.end);
        const lasts = free.filter(c => comesEarly(c, covered)).sort((a, b) => a.span.start - b.span.start);
        const pairs: LongShiftPair[] = [];
        for (const first of firsts) {
            if (pairs.length === empty) break;
            const last = lasts.find(card =>
                !used.has(card) && card.employeeId !== first.employeeId && card.span.start <= first.span.end);
            if (!last) continue;
            used.add(first).add(last);
            pairs.push([covering(first), covering(last)]);
        }
        if (pairs.length > 0) covers[key] = pairs;
    });
    return covers;
}
