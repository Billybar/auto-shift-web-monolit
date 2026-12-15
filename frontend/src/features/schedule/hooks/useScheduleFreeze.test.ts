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

// The card of BOARD, as the board's edits and locks name it
const CARD = { employeeId: 7, shiftId: 1, date: SUN };

interface Props {
    locationId: number;
    startDate: string;
    board: Assignment[] | null;
}

const PROPS: Props = { locationId: 5, startDate: SUN, board: BOARD };

const renderFreeze = () => renderHook(
    ({ locationId, startDate, board }: Props) => useScheduleFreeze(locationId, startDate, board),
    { initialProps: PROPS },
);

describe('useScheduleFreeze', () => {
    it('freezes nothing at first, so auto-assign gets no freeze', () => {
        const { result } = renderFreeze();

        expect(result.current.isActive).toBe(false);
        expect(result.current.request).toBeUndefined();
        expect(result.current.isFrozen({ shiftId: 1, positionId: 3, date: SUN, employeeId: 7 })).toBe(false);
    });

    it('sends the frozen parts with the board', () => {
        const { result } = renderFreeze();
        act(() => {
            result.current.toggleRow(1, 3);
            result.current.toggleDate(MON);
            result.current.toggleEmployee(7);
            result.current.toggleCard(CARD);
        });

        expect(result.current.request).toEqual({
            assignments: BOARD, rows: [{ shift_id: 1, position_id: 3 }], dates: [MON], employee_ids: [7],
            cards: [{ employee_id: 7, shift_id: 1, date: SUN }],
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
            rows: [{ shift_id: 1, position_id: 4 }, { shift_id: 2, position_id: 3 }], dates: [MON], employee_ids: [8], cards: [],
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

    describe('a single card', () => {
        const cell = { ...CARD, positionId: 3 };

        it('is frozen on its own, until toggled again', () => {
            const { result } = renderFreeze();
            act(() => result.current.toggleCard(CARD));

            expect(result.current.isActive).toBe(true);
            expect(result.current.isFrozen(cell)).toBe(true);
            expect(result.current.isFrozenByPart(cell)).toBe(false);
            // Neither another employee in the cell nor an empty slot of it
            expect(result.current.isFrozen({ ...cell, employeeId: 8 })).toBe(false);
            expect(result.current.isFrozen({ ...cell, employeeId: undefined })).toBe(false);

            act(() => result.current.toggleCard(CARD));
            expect(result.current.isActive).toBe(false);
        });

        it('keeps its own lock under a wider freeze', () => {
            const { result } = renderFreeze();
            act(() => {
                result.current.toggleCard(CARD);
                result.current.toggleDate(SUN);
            });
            expect(result.current.isFrozenByPart(cell)).toBe(true);

            act(() => result.current.toggleDate(SUN));
            expect(result.current.isFrozenByPart(cell)).toBe(false);
            expect(result.current.isFrozen(cell)).toBe(true);
        });

        it('keeps its lock when only its role or hours change', () => {
            const { result, rerender } = renderFreeze();
            act(() => result.current.toggleCard(CARD));

            rerender({ ...PROPS, board: [{ ...BOARD[0], position_id: 4, start_time: '08:00', end_time: '12:00' }] });

            expect(result.current.isFrozen(cell)).toBe(true);
        });

        it('loses its lock for good when it is moved, and the other locks stay', () => {
            const board = [...BOARD, { ...BOARD[0], employee_id: 8 }];
            const { result, rerender } = renderFreeze();
            rerender({ ...PROPS, board });
            act(() => {
                result.current.toggleCard(CARD);
                result.current.toggleCard({ ...CARD, employeeId: 8 });
            });

            rerender({ ...PROPS, board: [{ ...board[0], date: MON }, board[1]] });
            expect(result.current.selection.cards).toEqual([{ employee_id: 8, shift_id: 1, date: SUN }]);

            rerender({ ...PROPS, board });
            expect(result.current.isFrozen(cell)).toBe(false);
        });

        it('keeps its lock while the board is loading, e.g. back from another week', () => {
            const { result, rerender } = renderFreeze();
            act(() => result.current.toggleCard(CARD));

            rerender({ ...PROPS, startDate: NEXT_SUN, board: [] });
            rerender({ ...PROPS, board: null });
            expect(result.current.request).toBeUndefined();
            rerender(PROPS);

            expect(result.current.isFrozen(cell)).toBe(true);
        });
    });

    it("keeps each week's and location's own freeze", () => {
        const { result, rerender } = renderFreeze();
        act(() => result.current.toggleEmployee(7));

        rerender({ ...PROPS, startDate: NEXT_SUN });
        expect(result.current.isActive).toBe(false);
        rerender({ ...PROPS, locationId: 6 });
        expect(result.current.isActive).toBe(false);

        rerender(PROPS);
        expect(result.current.isEmployeeFrozen(7)).toBe(true);
    });

    it('clears the week on screen only', () => {
        const { result, rerender } = renderFreeze();
        act(() => result.current.toggleEmployee(7));
        rerender({ ...PROPS, startDate: NEXT_SUN });
        act(() => result.current.toggleDate(NEXT_SUN));

        act(() => result.current.clear());

        expect(result.current.isActive).toBe(false);
        rerender(PROPS);
        expect(result.current.isActive).toBe(true);
    });
});

describe('what is frozen, in words', () => {
    it('counts one or several of each part', () => {
        const row = { shift_id: 1, position_id: 3 };
        const card = { employee_id: 7, shift_id: 1, date: SUN };

        expect(summarizeFreeze({ rows: [row], dates: [SUN], employee_ids: [7], cards: [card] }))
            .toBe('שורה אחת · יום אחד · עובד אחד · שיבוץ אחד');
        expect(summarizeFreeze({ rows: [row, { ...row, shift_id: 2 }], dates: [], employee_ids: [7, 8, 9], cards: [card, { ...card, date: MON }] }))
            .toBe('2 שורות · 3 עובדים · 2 שיבוצים');
    });

    it('names each part, with the days in order', () => {
        const cards = [{ employee_id: 8, shift_id: 2, date: MON }, { employee_id: 9, shift_id: 1, date: SUN }];

        expect(describeFreeze({ rows: [{ shift_id: 1, position_id: 3 }], dates: [MON, SUN], employee_ids: [7], cards }, NAMES)).toEqual([
            'shift 1 · role 3', formatDayLabel(SUN), formatDayLabel(MON), 'emp 7',
            `emp 9 · shift 1 · ${formatDayLabel(SUN)}`, `emp 8 · shift 2 · ${formatDayLabel(MON)}`,
        ]);
    });
});
