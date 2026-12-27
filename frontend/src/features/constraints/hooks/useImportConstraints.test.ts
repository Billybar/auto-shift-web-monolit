import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { importConstraintsFromHtml } from '@/api/constraints';
import { upcomingSunday } from '@/lib/dates';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { createQueryWrapper } from '@/test/queryWrapper';
import type { ImportConstraintsResult } from '@/types';
import { htmlFileError, isCleanImport, useImportConstraints } from './useImportConstraints';

// queries.ts reads the module's fetchers, so they stay real
vi.mock('@/api/constraints', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraints')>()),
    importConstraintsFromHtml: vi.fn(),
}));

const LOCATION = 3;
const EXPORT = new File(['<html></html>'], 'Week.HTML', { type: 'text/html' });

const importResult = (processed: number, missing: string[] = [], notes = 0): ImportConstraintsResult => ({
    status: 'success', source: 'mishmarot',
    processed_employees_count: processed, imported_notes_count: notes,
    missing_employees: missing.map((external_id) => ({ external_id, name: null })),
    no_constraints_employees: [],
    department: null,
    unrecognized_cells: 0,
});

// Every cached view of submitted constraints
const CONSTRAINT_VIEWS = [['constraintBoard'], ['employeeConstraints'], ['constraintSubmissions']];

const renderImport = () => {
    const { client, wrapper } = createQueryWrapper();
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    return { ...renderHook(() => useImportConstraints(LOCATION), { wrapper }), invalidate };
};

describe('htmlFileError', () => {
    it('accepts .html and .htm in any case', () => {
        expect(htmlFileError(new File([], 'week.html'))).toBeNull();
        expect(htmlFileError(new File([], 'WEEK.HTM'))).toBeNull();
    });

    it('refuses any other file', () => {
        expect(htmlFileError(new File([], 'week.xlsx'))).toBe('יש לבחור קובץ HTML (סיומת ‎.html או ‎.htm).');
        expect(htmlFileError(new File([], 'html'))).not.toBeNull();
    });
});

describe('isCleanImport', () => {
    it('is clean only when everyone was linked and had constraints', () => {
        expect(isCleanImport(importResult(2))).toBe(true);
        expect(isCleanImport(importResult(2, ['111']))).toBe(false);
        expect(isCleanImport(importResult(0))).toBe(false);
        expect(isCleanImport({ ...importResult(2), no_constraints_employees: [{ employee_id: 7, name: null }] })).toBe(false);
        expect(isCleanImport({ ...importResult(2), unrecognized_cells: 1 })).toBe(false);
    });
});

describe('useImportConstraints', () => {
    beforeEach(() => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue(importResult(5));
    });

    it('starts on source detection and the upcoming week, with no file', () => {
        const { result } = renderImport();

        expect(result.current).toMatchObject({ file: null, source: '', weekStart: upcomingSunday(), error: null, result: null });
    });

    it('refuses a file that is not an HTML export', () => {
        const { result } = renderImport();

        act(() => result.current.chooseFile(new File([], 'week.pdf')));

        expect(result.current.file).toBeNull();
        expect(result.current.error).toBe('יש לבחור קובץ HTML (סיומת ‎.html או ‎.htm).');

        act(() => result.current.chooseFile(EXPORT));
        expect(result.current.file).toBe(EXPORT);
        expect(result.current.error).toBeNull();
    });

    it('asks for a file before importing', async () => {
        const { result } = renderImport();

        let clean = true;
        await act(async () => { clean = await result.current.submit(); });

        expect(clean).toBe(false);
        expect(result.current.error).toBe('יש לבחור קובץ HTML לייבוא.');
        expect(importConstraintsFromHtml).not.toHaveBeenCalled();
    });

    it('imports into the location, refreshes the constraints and reports a clean import', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue(importResult(5, [], 2));
        const { result, invalidate } = renderImport();
        act(() => {
            result.current.chooseFile(EXPORT);
            result.current.setSource('mishmarot');
            result.current.setWeekStart('2026-12-06');
        });

        let clean = false;
        await act(async () => { clean = await result.current.submit(); });

        expect(clean).toBe(true);
        expect(importConstraintsFromHtml).toHaveBeenCalledWith(EXPORT, 'mishmarot', '2026-12-06', LOCATION);
        CONSTRAINT_VIEWS.forEach(queryKey => expect(invalidate).toHaveBeenCalledWith({ queryKey }));
        expect(notify.success).toHaveBeenCalledWith('האילוצים יובאו מ-Mishmarot', 'עודכנו אילוצים עבור 5 עובדים ו-2 הערות.');
        expect(result.current.result).toBeNull();
    });

    it('leaves the source to the backend by default and names the one it detected', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({ ...importResult(4), source: 'yalam' });
        const { result } = renderImport();
        act(() => result.current.chooseFile(EXPORT));

        await act(() => result.current.submit());

        expect(importConstraintsFromHtml).toHaveBeenCalledWith(EXPORT, null, upcomingSunday(), LOCATION);
        expect(notify.success).toHaveBeenCalledWith('האילוצים יובאו מ-Yalam', 'עודכנו אילוצים עבור 4 עובדים.');
    });

    it('keeps a partial import on screen to explain the unlinked employees', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue(importResult(3, ['111', '222']));
        const { result, invalidate } = renderImport();
        act(() => result.current.chooseFile(EXPORT));

        let clean = true;
        await act(async () => { clean = await result.current.submit(); });

        expect(clean).toBe(false);
        // The mutation's data lands on a later tick
        await vi.waitFor(() => expect(result.current.result?.missing_employees.map((m) => m.external_id)).toEqual(['111', '222']));
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['constraintBoard'] });
        expect(notify.success).not.toHaveBeenCalled();
    });

    it("doesn't refresh anything when nobody was found in the file", async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue(importResult(0));
        const { result, invalidate } = renderImport();
        act(() => result.current.chooseFile(EXPORT));

        await act(() => result.current.submit());

        await vi.waitFor(() => expect(result.current.result?.processed_employees_count).toBe(0));
        expect(invalidate).not.toHaveBeenCalled();
    });

    it("explains a failed import with the backend's code", async () => {
        vi.mocked(importConstraintsFromHtml).mockRejectedValue(apiError(400, 'import_no_shift_definitions'));
        const { result } = renderImport();
        act(() => result.current.chooseFile(EXPORT));

        await act(() => result.current.submit());

        await vi.waitFor(() => expect(result.current.error).toBe('לא הוגדרו משמרות לאתר זה. הגדר משמרות לפני ייבוא אילוצים.'));
        expect(result.current.file).toBe(EXPORT);
    });
});
