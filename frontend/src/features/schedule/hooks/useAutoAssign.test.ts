import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { generateAutoSchedule } from '@/api/assignments';
import { notify } from '@/lib/notify';
import type { AutoScheduleFreeze, AutoScheduleResult, ShiftDayDemand } from '@/types';
import type { NameLookups } from './scheduleLabels';
import { useAutoAssign } from './useAutoAssign';

vi.mock('@/api/assignments', () => ({ generateAutoSchedule: vi.fn() }));

const SUN = '2026-11-29';
const DEMAND: Record<string, ShiftDayDemand> = {
    [`1|${SUN}|3`]: { shift_id: 1, position_id: 3, date: SUN, required_employees: 2, is_override: false },
};
const NAMES: NameLookups = {
    shiftName: id => `shift ${id}`,
    positionName: id => `role ${id}`,
    employeeName: id => `emp ${id}`,
};
const DRAFT = [{ employee_id: 7, shift_id: 1, date: SUN, position_id: 3 }];

const engineResult = (overrides: Partial<AutoScheduleResult> = {}): AutoScheduleResult => ({
    status: 'OPTIMAL',
    failure_reason: null,
    penalty_score: 4,
    draft_assignments: DRAFT,
    unfilled_slots: [],
    long_covers: [],
    warnings: [],
    rule_breaks: [],
    ...overrides,
});

const FREEZE: AutoScheduleFreeze = { assignments: DRAFT, rows: [], dates: [SUN], employee_ids: [], cards: [] };

const renderAutoAssign = (demandMap = DEMAND, freeze?: AutoScheduleFreeze) => {
    const onDraft = vi.fn();
    const hook = renderHook(
        ({ startDate }) => useAutoAssign({ locationId: 5, startDate, demandMap, names: NAMES, freeze, onDraft }),
        { initialProps: { startDate: SUN } },
    );
    return { ...hook, onDraft };
};

describe('useAutoAssign', () => {
    it('points to the weekly template when the week needs nobody', async () => {
        const { result } = renderAutoAssign({});
        await act(() => result.current.run());

        expect(generateAutoSchedule).not.toHaveBeenCalled();
        expect(result.current.issues).toMatchObject([{ variant: 'info', title: 'לא הוגדר תקן לשבוע זה' }]);
    });

    it('puts a clean result on the board and reports the score', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult());
        const { result, onDraft } = renderAutoAssign();
        await act(() => result.current.run());

        expect(generateAutoSchedule).toHaveBeenCalledWith(5, SUN, undefined, false);
        expect(onDraft).toHaveBeenCalledWith(DRAFT, `5|${SUN}`);
        expect(result.current.issues).toEqual([]);
        expect(notify.success).toHaveBeenCalledWith('נמצא שיבוץ אופטימלי', expect.stringContaining('4'));
    });

    it('lists the gaps and the inputs the engine set aside', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({
            unfilled_slots: [{ shift_id: 1, position_id: 3, date: SUN, missing: 1 }],
            warnings: [{ code: 'employee_skipped_no_positions', employee_id: 8 }],
        }));
        const { result, onDraft } = renderAutoAssign();
        await act(() => result.current.run());

        expect(onDraft).toHaveBeenCalled();
        // Nothing the schedule bends: one yellow alert, with the score
        expect(result.current.issues).toHaveLength(1);
        const [notes] = result.current.issues;
        expect(notes).toMatchObject({ variant: 'warning', title: 'השיבוץ הושלם, אבל נשארה עמדה אחת ריקה' });
        expect(notes.message).toContain('ציון קנסות: 4');
        expect(notes.items).toEqual(['emp 8: אין תפקיד פעיל, ולכן לא שובץ']);
        // The empty slots are folded under the arrow
        expect(notes.details?.label).toBe('פירוט העמדות הריקות');
        expect(notes.details?.items).toHaveLength(1);
        expect(notes.details?.items[0]).toContain('shift 1 · role 3: חסרים 1');
    });

    it('sends what is frozen, and says what it cost', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({
            warnings: [
                { code: 'must_work_frozen', employee_id: 8, shift_id: 1, date: SUN },
                { code: 'min_shifts_lowered', employee_id: 9, requested: 4, applied: 2 },
            ],
        }));
        const { result, onDraft } = renderAutoAssign(DEMAND, FREEZE);
        await act(() => result.current.run());

        expect(generateAutoSchedule).toHaveBeenCalledWith(5, SUN, FREEZE, false);
        expect(onDraft).toHaveBeenCalledWith(DRAFT, `5|${SUN}`);
        // Both bend a request: one red alert, nothing yellow
        expect(result.current.issues).toHaveLength(1);
        expect(result.current.issues[0]).toMatchObject({ variant: 'error', title: 'השיבוץ כולל חריגות מהכללים או מהבקשות' });
        expect(result.current.issues[0].message).toContain('ציון קנסות: 4');
        expect(result.current.issues[0].items?.[0]).toMatch(/^emp 8: אילוץ "חייב" .*shift 1.* לא התקיים, בגלל החלקים המוקפאים$/);
        expect(result.current.issues[0].items?.[1]).toBe('emp 9: מינימום המשמרות הורד מ-4 ל-2, כי לא ניתן היה לשבץ אותו ליותר משמרות במסגרת הכללים והאילוצים מחוץ לחלקים המוקפאים');
    });

    it("doesn't blame a freeze when nothing is frozen", async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({
            warnings: [{ code: 'min_shifts_lowered', employee_id: 9, requested: 4, applied: 2 }],
        }));
        const { result } = renderAutoAssign();
        await act(() => result.current.run());

        expect(result.current.issues).toHaveLength(1);
        expect(result.current.issues[0].items).toEqual(['emp 9: מינימום המשמרות הורד מ-4 ל-2, כי לא ניתן היה לשבץ אותו ליותר משמרות במסגרת הכללים והאילוצים']);
    });

    it('says when the engine could not prove the cut is the smallest', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({
            warnings: [
                { code: 'min_shifts_lowered', employee_id: 9, requested: 4, applied: 2 },
                { code: 'min_shifts_cut_unproven' },
            ],
        }));
        const { result } = renderAutoAssign();
        await act(() => result.current.run());

        // The cut and the note that it may not be the smallest are both red
        expect(result.current.issues.map(issue => issue.variant)).toEqual(['error']);
        expect(result.current.issues[0].items).toHaveLength(2);
        expect(result.current.issues[0].items?.[1]).toBe('המנוע לא הספיק לוודא שהורדת המינימום היא הקטנה ביותר האפשרית. אפשר להריץ שוב.');
    });

    it('keeps the board and explains an infeasible week', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({ status: 'FAILED', failure_reason: 'infeasible', draft_assignments: [] }));
        const { result, onDraft } = renderAutoAssign();
        await act(() => result.current.run());

        expect(onDraft).not.toHaveBeenCalled();
        expect(result.current.issues).toEqual([{
            variant: 'error',
            title: 'לא נמצא שיבוץ אפשרי',
            message: 'המערכת לא מצאה שיבוץ. נסה שוב, ואם זה חוזר פנה לתמיכה.',
        }]);
    });

    it('lists the rules the "must work" marks broke, and the slots staffed above their demand', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({
            rule_breaks: [
                { code: 'two_shifts_same_day', employee_id: 7, cells: [], date: SUN, by_must_work: true },
                { code: 'max_shifts', employee_id: 8, cells: [], count: 6, limit: 5, by_must_work: true },
            ],
            warnings: [{ code: 'must_work_over_demand', shift_id: 1, position_id: 3, date: SUN, extra: 1 }],
        }));
        const { result, onDraft } = renderAutoAssign();
        await act(() => result.current.run());

        expect(onDraft).toHaveBeenCalledWith(DRAFT, `5|${SUN}`);
        expect(result.current.issues).toHaveLength(1);
        expect(result.current.issues[0]).toMatchObject({ variant: 'error', title: 'השיבוץ כולל חריגות מהכללים או מהבקשות' });
        const items = result.current.issues[0].items ?? [];
        expect(items).toHaveLength(3);
        expect(items[0]).toMatch(/^emp 7: שתי משמרות ב.* \(לפי אילוץ "חייב"\)$/);
        expect(items[1]).toBe('emp 8: 6 משמרות, מעל המקסימום השבועי (5) (לפי אילוץ "חייב")');
        expect(items[2]).toMatch(/^.* · shift 1 · role 3: שובצו 1 מעל התקן, בגלל אילוצי "חייב"$/);
    });

    describe('long shifts', () => {
        const NEXT_WEEK = '2026-12-06';
        const COVER = { shift_id: 1, position_id: 3, date: SUN, employee_ids: [7, 8] };
        const GAP = { shift_id: 1, position_id: 3, date: SUN, missing: 1 };

        it('may be used only after the scheduler turns the option on, and stay on between runs', async () => {
            vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult());
            const { result } = renderAutoAssign();
            expect(result.current.useLongShifts).toBe(false);

            act(() => result.current.setUseLongShifts(true));
            await act(() => result.current.run());
            await act(() => result.current.run());

            expect(vi.mocked(generateAutoSchedule).mock.calls).toEqual([[5, SUN, undefined, true], [5, SUN, undefined, true]]);
            act(() => result.current.setUseLongShifts(false));
            expect(result.current.useLongShifts).toBe(false);
        });

        it('are off again in another week, and stay off back in the first one', () => {
            const { result, rerender } = renderAutoAssign();
            act(() => result.current.setUseLongShifts(true));

            rerender({ startDate: NEXT_WEEK });
            expect(result.current.useLongShifts).toBe(false);
            rerender({ startDate: SUN });
            expect(result.current.useLongShifts).toBe(false);
        });

        it('lists each covered slot with the two who cover it', async () => {
            vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({ long_covers: [COVER] }));
            const { result } = renderAutoAssign();
            act(() => result.current.setUseLongShifts(true));
            await act(() => result.current.run());

            expect(result.current.issues).toHaveLength(1);
            const [covers] = result.current.issues;
            expect(covers).toMatchObject({ variant: 'info', title: 'עמדה אחת מכוסה במשמרות ארוכות' });
            expect(covers.message).toContain('ציון קנסות: 4');
            expect(covers.items?.[0]).toMatch(/ · shift 1 · role 3: emp 7, ואז emp 8$/);
        });

        it('come after the empty slots that are left', async () => {
            vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({ long_covers: [COVER, COVER], unfilled_slots: [GAP] }));
            const { result } = renderAutoAssign();
            act(() => result.current.setUseLongShifts(true));
            await act(() => result.current.run());

            const [gaps, covers] = result.current.issues;
            expect(gaps.variant).toBe('warning');
            expect(gaps.items).toBeUndefined();
            expect(covers).toMatchObject({ variant: 'info', title: '2 עמדות מכוסות במשמרות ארוכות' });
            expect(covers.message).toBeUndefined();
        });

        it('say so when no pair could cover an empty slot, only when the option is on', async () => {
            vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({ unfilled_slots: [GAP] }));
            const { result } = renderAutoAssign();
            await act(() => result.current.run());
            expect(result.current.issues[0].items).toBeUndefined();

            act(() => result.current.setUseLongShifts(true));
            await act(() => result.current.run());
            expect(result.current.issues[0].items).toEqual([expect.stringMatching(/^לא נמצא זוג עובדים/)]);
        });
    });

    it('reports a failed request', async () => {
        vi.mocked(generateAutoSchedule).mockRejectedValue(new Error('offline'));
        const { result } = renderAutoAssign();
        await act(() => result.current.run());

        expect(result.current.issues).toMatchObject([{ variant: 'error', title: 'השיבוץ האוטומטי נכשל' }]);
        expect(result.current.isGenerating).toBe(false);
    });

    it('never shows an explanation that arrives after a week change', async () => {
        let answer!: (value: AutoScheduleResult) => void;
        vi.mocked(generateAutoSchedule).mockReturnValue(new Promise(resolve => { answer = resolve; }));
        const { result, rerender } = renderAutoAssign();

        let running!: Promise<void>;
        act(() => { running = result.current.run(); });
        rerender({ startDate: '2026-12-06' });
        await act(async () => {
            answer(engineResult({ status: 'FAILED', failure_reason: 'time_limit', draft_assignments: [] }));
            await running;
        });

        expect(result.current.issues).toEqual([]);
    });

    it('puts what the schedule bends in red above the empty slots, and one dismiss closes both', async () => {
        vi.mocked(generateAutoSchedule).mockResolvedValue(engineResult({
            unfilled_slots: [
                { shift_id: 1, position_id: 3, date: SUN, missing: 2 },
                { shift_id: 2, position_id: 3, date: SUN, missing: 1 },
            ],
            warnings: [
                { code: 'min_shifts_lowered', employee_id: 9, requested: 4, applied: 2 },
                { code: 'must_work_ignored', employee_id: 8, shift_id: 1, date: SUN },
            ],
        }));
        const { result } = renderAutoAssign();
        await act(() => result.current.run());

        const [breaks, notes] = result.current.issues;
        expect(result.current.issues).toHaveLength(2);
        expect(breaks).toMatchObject({ variant: 'error', title: 'השיבוץ כולל חריגות מהכללים או מהבקשות' });
        expect(breaks.message).toContain('ציון קנסות: 4');
        expect(breaks.items).toEqual(['emp 9: מינימום המשמרות הורד מ-4 ל-2, כי לא ניתן היה לשבץ אותו ליותר משמרות במסגרת הכללים והאילוצים']);
        // The title counts the missing people, not the slots
        expect(notes).toMatchObject({ variant: 'warning', title: 'השיבוץ הושלם, אבל נשארו 3 עמדות ריקות' });
        expect(notes.message).toBeUndefined();
        expect(notes.items).toHaveLength(1);
        expect(notes.items?.[0]).toMatch(/^emp 8: אילוץ "חייב" .* לא נלקח בחשבון/);
        expect(notes.details?.items).toHaveLength(2);
        expect(notes.details?.items[0]).toContain('shift 1 · role 3: חסרים 2');

        act(() => result.current.dismissIssues());
        expect(result.current.issues).toEqual([]);
    });
});
