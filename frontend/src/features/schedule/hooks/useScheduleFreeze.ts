// src/features/schedule/hooks/useScheduleFreeze.ts
// What the scheduler froze: auto-assign leaves these parts of the board exactly as they are
import { useState } from 'react';

import type { Assignment, AutoScheduleFreeze } from '@/types';
import { formatDayLabel } from './scheduleLabels';
import type { NameLookups } from './scheduleLabels';
import { boardKeyOf } from './scheduleWeek';

// The frozen parts; the board itself is added when auto-assign runs
export type FreezeSelection = Omit<AutoScheduleFreeze, 'assignments'>;

// One cell of the board, with the employee in it, if any
export interface FreezeCell {
    shiftId: number;
    positionId: number;
    date: string;
    employeeId?: number;
}

const NOTHING_FROZEN: FreezeSelection = { rows: [], dates: [], employee_ids: [] };

const toggle = <T>(list: T[], item: T): T[] =>
    (list.includes(item) ? list.filter(other => other !== item) : [...list, item]);

const count = (n: number, one: string, many: string) => (n === 1 ? one : `${n} ${many}`);

/** A short count of what is frozen, e.g. "שורה אחת · 2 ימים". */
export const summarizeFreeze = ({ rows, dates, employee_ids }: FreezeSelection): string => [
    ...(rows.length > 0 ? [count(rows.length, 'שורה אחת', 'שורות')] : []),
    ...(dates.length > 0 ? [count(dates.length, 'יום אחד', 'ימים')] : []),
    ...(employee_ids.length > 0 ? [count(employee_ids.length, 'עובד אחד', 'עובדים')] : []),
].join(' · ');

/** One line per frozen part, by name. */
export const describeFreeze = ({ rows, dates, employee_ids }: FreezeSelection, names: NameLookups): string[] => [
    ...rows.map(row => `${names.shiftName(row.shift_id)} · ${names.positionName(row.position_id)}`),
    ...[...dates].sort().map(formatDayLabel),
    ...employee_ids.map(names.employeeName),
];

/**
 * The rows (a role of a shift), days and employees frozen before the next auto-assign. Each location's
 * week has its own; they live only while the page is open, and are never saved.
 */
export function useScheduleFreeze(locationId: number | null, startDate: string) {
    const [byBoard, setByBoard] = useState<Record<string, FreezeSelection>>({});
    const boardKey = boardKeyOf(locationId, startDate);
    const selection = byBoard[boardKey] ?? NOTHING_FROZEN;

    const update = (change: (current: FreezeSelection) => FreezeSelection) =>
        setByBoard(prev => ({ ...prev, [boardKey]: change(prev[boardKey] ?? NOTHING_FROZEN) }));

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
    const clear = () => update(() => NOTHING_FROZEN);

    const isRowFrozen = (shiftId: number, positionId: number) =>
        selection.rows.some(row => row.shift_id === shiftId && row.position_id === positionId);
    const isDateFrozen = (date: string) => selection.dates.includes(date);
    const isEmployeeFrozen = (employeeId: number) => selection.employee_ids.includes(employeeId);
    /** Frozen by its row, its day or the employee in it. */
    const isFrozen = ({ shiftId, positionId, date, employeeId }: FreezeCell) =>
        isRowFrozen(shiftId, positionId) || isDateFrozen(date)
        || (employeeId !== undefined && isEmployeeFrozen(employeeId));

    const isActive = selection.rows.length + selection.dates.length + selection.employee_ids.length > 0;

    /** The freeze to send with auto-assign, with the board as it is on screen; undefined when nothing is frozen. */
    const toRequest = (assignments: Assignment[]): AutoScheduleFreeze | undefined =>
        (isActive ? { ...selection, assignments } : undefined);

    return {
        selection,
        isActive,
        toggleRow,
        toggleDate,
        toggleEmployee,
        clear,
        isRowFrozen,
        isDateFrozen,
        isEmployeeFrozen,
        isFrozen,
        toRequest,
    };
}

export type ScheduleFreeze = ReturnType<typeof useScheduleFreeze>;
