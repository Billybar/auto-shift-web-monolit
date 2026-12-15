// src/features/schedule/hooks/useScheduleFreeze.ts
// What the scheduler froze: auto-assign leaves these parts of the board exactly as they are
import { useState } from 'react';

import type { Assignment, AutoScheduleFreeze } from '@/types';
import type { Placement } from './scheduleEdits';
import { formatDayLabel } from './scheduleLabels';
import type { NameLookups } from './scheduleLabels';
import { boardKeyOf } from './scheduleWeek';

// The frozen parts; the board itself is added when auto-assign runs
export type FreezeSelection = Omit<AutoScheduleFreeze, 'assignments'>;
type FrozenCard = FreezeSelection['cards'][number];

// One cell of the board, with the employee in it, if any
export interface FreezeCell {
    shiftId: number;
    positionId: number;
    date: string;
    employeeId?: number;
}

const NOTHING_FROZEN: FreezeSelection = { rows: [], dates: [], employee_ids: [], cards: [] };

const toggle = <T>(list: T[], item: T): T[] =>
    (list.includes(item) ? list.filter(other => other !== item) : [...list, item]);

const isSameCard = (a: FrozenCard, b: FrozenCard) =>
    a.employee_id === b.employee_id && a.shift_id === b.shift_id && a.date === b.date;

const toCard = ({ employeeId, shiftId, date }: Placement): FrozenCard =>
    ({ employee_id: employeeId, shift_id: shiftId, date });

const count = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`);

/** A short count of what is frozen, e.g. "שורה אחת · 2 ימים". */
export const summarizeFreeze = ({ rows, dates, employee_ids, cards }: FreezeSelection): string => [
    ...(rows.length > 0 ? [count(rows.length, 'שורה אחת', 'שורות')] : []),
    ...(dates.length > 0 ? [count(dates.length, 'יום אחד', 'ימים')] : []),
    ...(employee_ids.length > 0 ? [count(employee_ids.length, 'עובד אחד', 'עובדים')] : []),
    ...(cards.length > 0 ? [count(cards.length, 'שיבוץ אחד', 'שיבוצים')] : []),
].join(' · ');

/** One line per frozen part, by name. */
export const describeFreeze = ({ rows, dates, employee_ids, cards }: FreezeSelection, names: NameLookups): string[] => [
    ...rows.map(row => `${names.shiftName(row.shift_id)} · ${names.positionName(row.position_id)}`),
    ...[...dates].sort().map(formatDayLabel),
    ...employee_ids.map(names.employeeName),
    ...[...cards].sort((a, b) => a.date.localeCompare(b.date))
        .map(card => `${names.employeeName(card.employee_id)} · ${names.shiftName(card.shift_id)} · ${formatDayLabel(card.date)}`),
];

/**
 * The rows (a role of a shift), days, employees and single cards frozen before the next auto-assign.
 * Each location's week has its own; they live only while the page is open, and are never saved.
 * `board` is the week's cards as on screen, or null while they are unknown (loading, or failed to load).
 */
export function useScheduleFreeze(locationId: number | null, startDate: string, board: Assignment[] | null) {
    const [byBoard, setByBoard] = useState<Record<string, FreezeSelection>>({});
    const boardKey = boardKeyOf(locationId, startDate);
    const selection = byBoard[boardKey] ?? NOTHING_FROZEN;

    const update = (change: (current: FreezeSelection) => FreezeSelection) =>
        setByBoard(prev => ({ ...prev, [boardKey]: change(prev[boardKey] ?? NOTHING_FROZEN) }));

    // A card that was moved, replaced or removed loses its lock for good. Dropped during render, so
    // the lock doesn't come back if the same employee lands there again.
    const isOnBoard = (card: FrozenCard) => !board || board.some(a => isSameCard(a, card));
    if (!selection.cards.every(isOnBoard)) {
        update(current => ({ ...current, cards: current.cards.filter(isOnBoard) }));
    }

    const toggleRow = (shiftId: number, positionId: number) => update(current => {
        const others = current.rows.filter(row => row.shift_id !== shiftId || row.position_id !== positionId);
        return {
            ...current,
            rows: others.length < current.rows.length ? others : [...others, { shift_id: shiftId, position_id: positionId }],
        };
    });
    const toggleDate = (date: string) =>
        update(current => ({ ...current, dates: toggle(current.dates, date) }));
    const toggleEmployee = (employeeId: number) =>
        update(current => ({ ...current, employee_ids: toggle(current.employee_ids, employeeId) }));
    const toggleCard = (placement: Placement) => update(current => {
        const card = toCard(placement);
        const others = current.cards.filter(other => !isSameCard(other, card));
        return { ...current, cards: others.length < current.cards.length ? others : [...others, card] };
    });
    const clear = () => update(() => NOTHING_FROZEN);

    const isRowFrozen = (shiftId: number, positionId: number) =>
        selection.rows.some(row => row.shift_id === shiftId && row.position_id === positionId);
    const isDateFrozen = (date: string) => selection.dates.includes(date);
    const isEmployeeFrozen = (employeeId: number) => selection.employee_ids.includes(employeeId);
    const isCardFrozen = (placement: Placement) =>
        selection.cards.some(card => isSameCard(card, toCard(placement)));
    /** Frozen by its row, its day or the employee in it: unfrozen from there, not from the card. */
    const isFrozenByPart = ({ shiftId, positionId, date, employeeId }: FreezeCell) =>
        isRowFrozen(shiftId, positionId) || isDateFrozen(date)
        || (employeeId !== undefined && isEmployeeFrozen(employeeId));
    /** Frozen as part of something wider, or on its own. */
    const isFrozen = (cell: FreezeCell) =>
        isFrozenByPart(cell) || (cell.employeeId !== undefined && isCardFrozen({ ...cell, employeeId: cell.employeeId }));

    const isActive = Object.values(selection).some(parts => parts.length > 0);

    /** The freeze to send with auto-assign, with the board as it is on screen; undefined when nothing is frozen. */
    const request: AutoScheduleFreeze | undefined = isActive && board ? { ...selection, assignments: board } : undefined;

    return {
        selection,
        isActive,
        toggleRow,
        toggleDate,
        toggleEmployee,
        toggleCard,
        clear,
        isRowFrozen,
        isDateFrozen,
        isEmployeeFrozen,
        isFrozenByPart,
        isFrozen,
        request,
    };
}

export type ScheduleFreeze = ReturnType<typeof useScheduleFreeze>;
