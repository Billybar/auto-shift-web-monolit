import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getLocationRules, updateLocationRules } from '@/api/locations';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { createQueryWrapper } from '@/test/queryWrapper';
import type { LocationRules } from '@/types';
import { useLocationRules } from './useLocationRules';

vi.mock('@/api/locations', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/locations')>()),
    getLocationRules: vi.fn(),
    updateLocationRules: vi.fn(),
}));

const ROLLING: LocationRules = { id: 1, location_id: 5, work_streak_scope: 'rolling', limit_weekend_streak: false };

const renderRules = async (initialLocationId: number | null = 5) => {
    const { wrapper } = createQueryWrapper();
    const hook = renderHook(({ locationId }) => useLocationRules(locationId), {
        wrapper, initialProps: { locationId: initialLocationId },
    });
    if (initialLocationId) await waitFor(() => expect(hook.result.current.values).not.toBeNull());
    return hook;
};

describe('useLocationRules', () => {
    beforeEach(() => {
        vi.mocked(getLocationRules).mockImplementation(async (locationId) => ({ ...ROLLING, location_id: locationId }));
        vi.mocked(updateLocationRules).mockImplementation(async (locationId, rules) => ({
            ...ROLLING, location_id: locationId, ...rules,
        }));
    });

    it('fetches nothing without a location', async () => {
        const { result } = await renderRules(null);

        expect(getLocationRules).not.toHaveBeenCalled();
        expect(result.current.values).toBeNull();
        expect(await result.current.save()).toBe(false);
    });

    it('edits a draft over the saved rules, which discard drops', async () => {
        const { result } = await renderRules();
        expect(result.current.isDirty).toBe(false);

        act(() => result.current.setRule('work_streak_scope', 'week'));
        expect(result.current.values).toEqual({ work_streak_scope: 'week', limit_weekend_streak: false });
        expect(result.current.isDirty).toBe(true);

        act(() => result.current.discard());
        expect(result.current.values).toEqual({ work_streak_scope: 'rolling', limit_weekend_streak: false });
        expect(result.current.isDirty).toBe(false);
    });

    it('saves the draft, which then becomes the saved rules', async () => {
        const { result } = await renderRules();
        act(() => result.current.setRule('work_streak_scope', 'week'));

        let ok = false;
        await act(async () => { ok = await result.current.save(); });

        expect(ok).toBe(true);
        expect(updateLocationRules).toHaveBeenCalledWith(5, { work_streak_scope: 'week', limit_weekend_streak: false });
        expect(result.current.values).toEqual({ work_streak_scope: 'week', limit_weekend_streak: false });
        expect(result.current.isDirty).toBe(false);
        expect(notify.success).toHaveBeenCalledWith('כללי השיבוץ נשמרו');
    });

    it('edits and saves the weekend limit beside the work streak', async () => {
        const { result } = await renderRules();
        act(() => result.current.setRule('limit_weekend_streak', true));
        expect(result.current.isDirty).toBe(true);

        await act(async () => { await result.current.save(); });

        expect(updateLocationRules).toHaveBeenCalledWith(5, { work_streak_scope: 'rolling', limit_weekend_streak: true });
        expect(result.current.values).toEqual({ work_streak_scope: 'rolling', limit_weekend_streak: true });
        expect(result.current.isDirty).toBe(false);
    });

    it('keeps the draft and says why when the save fails', async () => {
        vi.mocked(updateLocationRules).mockRejectedValue(apiError(500));
        const { result } = await renderRules();
        act(() => result.current.setRule('work_streak_scope', 'week'));

        let ok = true;
        await act(async () => { ok = await result.current.save(); });

        expect(ok).toBe(false);
        await vi.waitFor(() => expect(result.current.saveError).toBeTruthy());
        expect(result.current.isDirty).toBe(true);
        expect(notify.success).not.toHaveBeenCalled();
    });

    it("doesn't show one location's draft on another", async () => {
        const { result, rerender } = await renderRules();
        act(() => result.current.setRule('work_streak_scope', 'week'));

        rerender({ locationId: 6 });

        await waitFor(() => expect(getLocationRules).toHaveBeenCalledWith(6));
        await waitFor(() => expect(result.current.values).toEqual({ work_streak_scope: 'rolling', limit_weekend_streak: false }));
        expect(result.current.isDirty).toBe(false);
    });
});
