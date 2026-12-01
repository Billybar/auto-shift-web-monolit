import { useQuery } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { shiftDefinitionsQuery } from '@/api/queries';
import { getShiftDefinitions, updateShiftDefinition } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testShift } from '@/test/fixtures';
import { createQueryWrapper } from '@/test/queryWrapper';
import { useShiftAppearance } from './useShiftAppearance';

vi.mock('@/api/shiftDefinitions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/shiftDefinitions')>()),
    getShiftDefinitions: vi.fn(),
    updateShiftDefinition: vi.fn(),
}));

const LOCATION = 5;
const SHIFTS = [testShift(1), testShift(2, { color: 'EFF6FF' })];

/** The hook as the board uses it, next to the shift list it changes. */
const renderAppearance = async (locationId: number | null = LOCATION) => {
    const { wrapper } = createQueryWrapper();
    const hook = renderHook(() => ({
        shifts: useQuery(shiftDefinitionsQuery(LOCATION)).data,
        ...useShiftAppearance(locationId),
    }), { wrapper });
    await waitFor(() => expect(hook.result.current.shifts).toEqual(SHIFTS));
    vi.mocked(getShiftDefinitions).mockClear();
    return hook;
};

describe('useShiftAppearance', () => {
    beforeEach(() => {
        vi.mocked(updateShiftDefinition).mockImplementation(async (id, data) => testShift(id, data));
        vi.mocked(getShiftDefinitions).mockResolvedValue(SHIFTS);
    });

    it('changes the shift on the board at once, saves it and refetches', async () => {
        let finish = () => {};
        vi.mocked(updateShiftDefinition).mockImplementation((id, data) =>
            new Promise(resolve => { finish = () => resolve(testShift(id, data)); }));
        const { result } = await renderAppearance();

        act(() => result.current.update(1, { divider_below: 'thick' }));

        await waitFor(() => expect(result.current.shifts?.[0].divider_below).toBe('thick'));
        expect(result.current.savingId).toBe(1);
        expect(updateShiftDefinition).toHaveBeenCalledWith(1, { divider_below: 'thick' });
        // Another change waits for this one
        act(() => result.current.update(2, { color: 'ECFDF5' }));
        expect(updateShiftDefinition).toHaveBeenCalledTimes(1);

        act(() => finish());
        await waitFor(() => expect(result.current.savingId).toBeNull());
        await waitFor(() => expect(getShiftDefinitions).toHaveBeenCalledWith(LOCATION));
        expect(notify.error).not.toHaveBeenCalled();
    });

    it('sends a cleared colour as null', async () => {
        const { result } = await renderAppearance();

        act(() => result.current.update(2, { color: null }));

        await waitFor(() => expect(updateShiftDefinition).toHaveBeenCalledWith(2, { color: null }));
    });

    it('shows a failed change and puts back the look before it', async () => {
        const failure = apiError(500);
        vi.mocked(updateShiftDefinition).mockRejectedValue(failure);
        const { result } = await renderAppearance();
        // The refetch fails too: the board still goes back to the look before the change
        vi.mocked(getShiftDefinitions).mockRejectedValue(apiError(500));

        act(() => result.current.update(2, { color: null }));

        await waitFor(() => expect(notify.error).toHaveBeenCalledWith(failure, 'שמירת עיצוב המשמרת נכשלה'));
        expect(result.current.shifts?.[1].color).toBe('EFF6FF');
    });

    it('does nothing without a location', async () => {
        const { result } = await renderAppearance(null);

        act(() => result.current.update(1, { color: 'ECFDF5' }));

        expect(updateShiftDefinition).not.toHaveBeenCalled();
    });
});
