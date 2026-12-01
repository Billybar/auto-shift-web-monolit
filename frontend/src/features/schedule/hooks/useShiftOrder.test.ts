import { useQuery } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { shiftDefinitionsQuery } from '@/api/queries';
import { getShiftDefinitions, updateShiftDefinition } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testShift } from '@/test/fixtures';
import { createQueryWrapper } from '@/test/queryWrapper';
import type { ShiftDefinition } from '@/types';
import { useShiftOrder } from './useShiftOrder';

vi.mock('@/api/shiftDefinitions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/shiftDefinitions')>()),
    getShiftDefinitions: vi.fn(),
    updateShiftDefinition: vi.fn(),
}));

const LOCATION = 5;
// A location that never reordered: every shift at 0, in the order of the hours
const SHIFTS = [testShift(1), testShift(2), testShift(3)];

const ids = (shifts: ShiftDefinition[] | undefined) => shifts?.map(s => s.id);

/** The hook as the board uses it: on the shift list it reads from the query. */
const renderOrder = async () => {
    const { wrapper } = createQueryWrapper();
    const hook = renderHook(() => {
        const shifts = useQuery(shiftDefinitionsQuery(LOCATION)).data;
        return { shifts, ...useShiftOrder(LOCATION, shifts ?? []) };
    }, { wrapper });
    await waitFor(() => expect(hook.result.current.shifts).toEqual(SHIFTS));
    vi.mocked(getShiftDefinitions).mockClear();
    return hook;
};

describe('useShiftOrder', () => {
    beforeEach(() => {
        vi.mocked(updateShiftDefinition).mockImplementation(async (id, data) => testShift(id, data));
        vi.mocked(getShiftDefinitions).mockResolvedValue(SHIFTS);
    });

    it('moves the shift on the board at once and saves the whole new order', async () => {
        const pending: (() => void)[] = [];
        vi.mocked(updateShiftDefinition).mockImplementation((id, data) =>
            new Promise(resolve => { pending.push(() => resolve(testShift(id, data))); }));
        const { result } = await renderOrder();

        act(() => result.current.move(3, -1));

        await waitFor(() => expect(ids(result.current.shifts)).toEqual([1, 3, 2]));
        expect(result.current.movingId).toBe(3);
        // The first move numbers the whole list; shift 1 is already 0
        expect(updateShiftDefinition).toHaveBeenCalledTimes(2);
        expect(updateShiftDefinition).toHaveBeenCalledWith(3, { sort_order: 1 });
        expect(updateShiftDefinition).toHaveBeenCalledWith(2, { sort_order: 2 });

        act(() => pending.forEach(finish => finish()));
        await waitFor(() => expect(result.current.movingId).toBeNull());
    });

    it('refetches the shifts after a move', async () => {
        const { result } = await renderOrder();

        act(() => result.current.move(1, 1));

        await waitFor(() => expect(getShiftDefinitions).toHaveBeenCalledWith(LOCATION));
        expect(notify.error).not.toHaveBeenCalled();
    });

    it('shows a failed move and puts back what the server has', async () => {
        const failure = apiError(500);
        vi.mocked(updateShiftDefinition).mockRejectedValue(failure);
        const { result } = await renderOrder();
        // The refetch fails too: the board still goes back to the order before the move
        vi.mocked(getShiftDefinitions).mockRejectedValue(apiError(500));

        act(() => result.current.move(2, 1));

        await waitFor(() => expect(notify.error).toHaveBeenCalledWith(failure, 'שינוי סדר המשמרות נכשל'));
        expect(ids(result.current.shifts)).toEqual([1, 2, 3]);
        await waitFor(() => expect(getShiftDefinitions).toHaveBeenCalledWith(LOCATION));
    });

    it('ignores a move past either end, and an unknown shift', async () => {
        const { result } = await renderOrder();

        act(() => {
            result.current.move(1, -1);
            result.current.move(3, 1);
            result.current.move(99, 1);
        });

        expect(updateShiftDefinition).not.toHaveBeenCalled();
    });
});
