import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { Assignment } from '@/types';
import { formatDayLabel } from './scheduleLabels';
import type { NameLookups } from './scheduleLabels';
import { describeFreeze, summarizeFreeze, useScheduleFreeze } from './useScheduleFreeze';

const SUN = '2026-11-29';
const MON = '2026-11-30';
const NEXT_SUN = '2026-12-06';
const BOARD: Assignment[] = [{ employee_id: 7, shift_id: 1, position_id: 3, date: SUN }];
const NAMES: NameLookups = {
    shiftName: id => `shift ${id}`,
    positionName: id => `role ${id}`,
    employeeName: id => `emp ${id}`,
};

const renderFreeze = () => renderHook(
    ({ locationId, startDate }) => useScheduleFreeze(locationId, startDate),
    { initialProps: { locationId: 5, startDate: SUN } },
);

describe('useScheduleFreeze', () => {
    it('freezes nothing at first, so auto-assign gets no freeze', () => {
        const { result } = renderFreeze();

        expect(result.current.isActive).toBe(false);
        expect(result.current.toRequest(BOARD)).toBeUndefined();
        expect(result.current.isFrozen({ shiftId: 1, positionId: 3, date: SUN, employeeId: 7 })).toBe(false);
    });

    it('sends the frozen parts with the board', () => {
        const { result } = renderFreeze();
        act(() => {
            result.current.toggleRow(1, 3);
            result.current.toggleDate(MON);
            result.current.toggleEmployee(7);
        });

        expect(result.current.toRequest(BOARD)).toEqual({
            assignments: BOARD, rows: [{ shift_id: 1, position_id: 3 }], dates: [MON], employee_ids: [7],
        });
    });

    it('unfreezes only the part that is toggled again', () => {
        const { result } = renderFreeze();
        act(() => {
            result.current.toggleRow(1, 3);
            result.current.toggleRow(1, 4);
            result.current.toggleRow(2, 3);
            result.current.toggleDate(SUN);
            result.current.toggleDate(MON);
            result.current.toggleEmployee(7);
            result.current.toggleEmployee(8);
        });
        act(() => {
            result.current.toggleRow(1, 3);
            result.current.toggleDate(SUN);
            result.current.toggleEmployee(7);
        });

        expect(result.current.selection).toEqual({
            rows: [{ shift_id: 1, position_id: 4 }, { shift_id: 2, position_id: 3 }], dates: [MON], employee_ids: [8],
        });
        expect(result.current.isRowFrozen(1, 3)).toBe(false);
        expect(result.current.isRowFrozen(1, 4)).toBe(true);
        expect(result.current.isDateFrozen(MON)).toBe(true);
        expect(result.current.isEmployeeFrozen(8)).toBe(true);
    });

    it('a cell is frozen by its row, its day or the employee in it', () => {
        const { result } = renderFreeze();
        act(() => {
            result.current.toggleRow(1, 3);
            result.current.toggleDate(MON);
            result.current.toggleEmployee(7);
        });
        const open = { shiftId: 2, positionId: 3, date: SUN };

        expect(result.current.isFrozen({ ...open, shiftId: 1 })).toBe(true);
        expect(result.current.isFrozen({ ...open, date: MON })).toBe(true);
        expect(result.current.isFrozen({ ...open, employeeId: 7 })).toBe(true);
        expect(result.current.isFrozen({ ...open, employeeId: 8 })).toBe(false);
        expect(result.current.isFrozen(open)).toBe(false);
    });

    it("keeps each week's and location's own freeze", () => {
        const { result, rerender } = renderFreeze();
        act(() => result.current.toggleEmployee(7));

        rerender({ locationId: 5, startDate: NEXT_SUN });
        expect(result.current.isActive).toBe(false);
        rerender({ locationId: 6, startDate: SUN });
        expect(result.current.isActive).toBe(false);

        rerender({ locationId: 5, startDate: SUN });
        expect(result.current.isEmployeeFrozen(7)).toBe(true);
    });

    it('clears the week on screen only', () => {
        const { result, rerender } = renderFreeze();
        act(() => result.current.toggleEmployee(7));
        rerender({ locationId: 5, startDate: NEXT_SUN });
        act(() => result.current.toggleDate(NEXT_SUN));

        act(() => result.current.clear());

        expect(result.current.isActive).toBe(false);
        rerender({ locationId: 5, startDate: SUN });
        expect(result.current.isActive).toBe(true);
    });
});

describe('what is frozen, in words', () => {
    it('counts one or several of each part', () => {
        const row = { shift_id: 1, position_id: 3 };

        expect(summarizeFreeze({ rows: [row], dates: [SUN], employee_ids: [7] })).toBe('שורה אחת · יום אחד · עובד אחד');
        expect(summarizeFreeze({ rows: [row, { ...row, shift_id: 2 }], dates: [], employee_ids: [7, 8, 9] })).toBe('2 שורות · 3 עובדים');
    });

    it('names each part, with the days in order', () => {
        expect(describeFreeze({ rows: [{ shift_id: 1, position_id: 3 }], dates: [MON, SUN], employee_ids: [7] }, NAMES)).toEqual([
            'shift 1 · role 3', formatDayLabel(SUN), formatDayLabel(MON), 'emp 7',
        ]);
    });
});
