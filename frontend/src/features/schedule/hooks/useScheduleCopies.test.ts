import { renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { getScheduleCopies } from '@/api/scheduleCopies';
import { testEmployee, testPosition, testShift } from '@/test/fixtures';
import { createQueryWrapper } from '@/test/queryWrapper';
import type { SkippedCopyCard } from '@/types';
import { formatDayLabel, makeNameLookups } from './scheduleLabels';
import { describeSkippedCard, useScheduleCopiesUsage } from './useScheduleCopies';

vi.mock('@/api/scheduleCopies');

const SUNDAY = '2026-12-13';

describe('describeSkippedCard', () => {
    const employees = { 7: testEmployee(7) };
    const names = makeNameLookups([testShift(1)], [testPosition(3)], employees);
    const card = (overrides: Partial<SkippedCopyCard>): SkippedCopyCard => ({
        employee_id: 7, shift_id: 1, position_id: 3, date: SUNDAY, reason: 'employee_gone', ...overrides,
    });
    const day = formatDayLabel(SUNDAY);

    it.each([
        ['an inactive employee', {}, `עובד 7 · ${day} · בוקר · העובד כבר לא פעיל באתר`],
        ['a deleted employee', { employee_id: 8 }, `עובד שנמחק · ${day} · בוקר · העובד כבר לא פעיל באתר`],
        ['a deleted shift', { shift_id: 2, reason: 'shift_gone' }, `עובד 7 · ${day} · המשמרת נמחקה`],
        ['a deleted role', { position_id: 4, reason: 'position_gone' }, `עובד 7 · ${day} · בוקר · התפקיד נמחק`],
    ] as [string, Partial<SkippedCopyCard>, string][])('names %s', (_name, overrides, expected) => {
        expect(describeSkippedCard(card(overrides), names, employees)).toBe(expected);
    });
});

describe('useScheduleCopiesUsage', () => {
    it('counts the copies of the week', async () => {
        vi.mocked(getScheduleCopies).mockResolvedValue([
            { id: 1, slot: 1, name: 'א', created_at: '2026-12-10T10:00:00Z', created_by_name: null },
        ]);
        const { result } = renderHook(() => useScheduleCopiesUsage(5, SUNDAY, true), { wrapper: createQueryWrapper().wrapper });

        expect(result.current).toBeNull();
        await waitFor(() => expect(result.current).toBe('1/2'));
        expect(getScheduleCopies).toHaveBeenCalledWith(5, SUNDAY);
    });

    it('asks for nothing without a location or for an employee', () => {
        renderHook(() => useScheduleCopiesUsage(null, SUNDAY, true), { wrapper: createQueryWrapper().wrapper });
        renderHook(() => useScheduleCopiesUsage(5, SUNDAY, false), { wrapper: createQueryWrapper().wrapper });
        expect(getScheduleCopies).not.toHaveBeenCalled();
    });
});
