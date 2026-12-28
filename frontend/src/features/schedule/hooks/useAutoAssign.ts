// src/features/schedule/hooks/useAutoAssign.ts
import { useState } from 'react';

import { generateAutoSchedule } from '@/api/assignments';
import { logError, toAppError } from '@/api/errors';
import { notify } from '@/lib/notify';
import type { Assignment, AutoScheduleFreeze, AutoScheduleResult, ShiftDayDemand } from '@/types';
import { formatDayLabel } from './scheduleLabels';
import type { NameLookups } from './scheduleLabels';
import { describeViolation } from './useScheduleCheck';
import { boardKeyOf } from './scheduleWeek';

// Outcome of the last auto-assign run that needs explaining; shown above the grid until dismissed
export interface EngineIssue {
    variant: 'error' | 'warning' | 'info';
    title: string;
    message?: string;
    items?: string[];
    // A long list kept folded under an arrow (the empty slots)
    details?: { label: string; items: string[] };
}

// The engine's notes, by how much they need the scheduler's attention
export interface EngineResultLines {
    // The schedule bends a rule or a request: rules broken for "must work" marks, slots staffed above
    // their demand, marks missed because of a freeze, lowered weekly minimums (and a cut not proven smallest)
    breaks: string[];
    // One line per empty slot, by role and day
    gaps: string[];
    // One line per slot two long shifts cover, with who works them
    covers: string[];
    // The inputs the engine set aside
    notes: string[];
}

/**
 * One line per gap the engine left, per input it set aside, and per rule it broke for "must work" marks
 * (they win over the rules), by role and day. `hasFreeze`: parts of the board were frozen.
 */
export const describeEngineResult = (response: AutoScheduleResult, names: NameLookups, hasFreeze = false): EngineResultLines => {
    const { shiftName, positionName, employeeName } = names;

    const breaks = response.rule_breaks.map(issue => describeViolation(issue, names));
    const gaps = response.unfilled_slots.map(slot =>
        `${formatDayLabel(slot.date)} · ${shiftName(slot.shift_id)} · ${positionName(slot.position_id)}: חסרים ${slot.missing}`
    );
    const covers = response.long_covers.map(cover =>
        `${formatDayLabel(cover.date)} · ${shiftName(cover.shift_id)} · ${positionName(cover.position_id)}: ${cover.employee_ids.map(employeeName).join(', ואז ')}`
    );
    const notes: string[] = [];
    for (const warning of response.warnings) {
        switch (warning.code) {
            case 'employee_skipped_no_positions':
                notes.push(`${employeeName(warning.employee_id)}: אין תפקיד פעיל, ולכן לא שובץ`);
                break;
            case 'must_work_ignored':
                notes.push(`${employeeName(warning.employee_id)}: אילוץ "חייב" ב${formatDayLabel(warning.date)} (${shiftName(warning.shift_id)}) לא נלקח בחשבון, כי המשמרת לא צריכה אף תפקיד שלו`);
                break;
            case 'must_work_frozen':
                breaks.push(`${employeeName(warning.employee_id)}: אילוץ "חייב" ב${formatDayLabel(warning.date)} (${shiftName(warning.shift_id)}) לא התקיים, בגלל החלקים המוקפאים`);
                break;
            case 'min_shifts_lowered':
                breaks.push(`${employeeName(warning.employee_id)}: מינימום המשמרות הורד מ-${warning.requested} ל-${warning.applied}, כי לא ניתן היה לשבץ אותו ליותר משמרות במסגרת הכללים והאילוצים${hasFreeze ? ' מחוץ לחלקים המוקפאים' : ''}`);
                break;
            case 'min_shifts_cut_unproven':
                breaks.push('המנוע לא הספיק לוודא שהורדת המינימום היא הקטנה ביותר האפשרית. אפשר להריץ שוב.');
                break;
            case 'must_work_over_demand':
                breaks.push(`${formatDayLabel(warning.date)} · ${shiftName(warning.shift_id)} · ${positionName(warning.position_id)}: שובצו ${warning.extra} מעל התקן, בגלל אילוצי "חייב"`);
                break;
        }
    }
    return { breaks, gaps, covers, notes };
};

// One stable empty list, so a render without alerts hands out the same value
const NO_ISSUES: EngineIssue[] = [];

interface AutoAssignOptions {
    locationId: number | null;
    startDate: string;
    demandMap: Record<string, ShiftDayDemand>;
    names: NameLookups;
    // What to keep as it is, with the board on screen; missing when nothing is frozen
    freeze?: AutoScheduleFreeze;
    // Puts the engine's draft on the board of `boardKey`'s week; saving it is a separate step
    onDraft: (assignments: Assignment[], boardKey: string) => void;
}

/**
 * Runs the engine on the week and explains the outcome, in at most one alert per variant: the red one
 * (what the schedule bends), the yellow one, then the slots covered by long shifts. The explanation stays
 * until dismissed, the next run, or a week or location change.
 * `useLongShifts` is the scheduler's choice for the next runs of this week: off until they turn it on.
 */
export function useAutoAssign({ locationId, startDate, demandMap, names, freeze, onDraft }: AutoAssignOptions) {
    const [isGenerating, setIsGenerating] = useState(false);

    // The explanation belongs to one location and week, like the board (see useScheduleBoard)
    const boardKey = boardKeyOf(locationId, startDate);
    const [shown, setShown] = useState<{ key: string; issues: EngineIssue[] }>({ key: boardKey, issues: [] });
    if (shown.key !== boardKey) {
        setShown({ key: boardKey, issues: [] });
    }
    const issues = shown.key === boardKey ? shown.issues : NO_ISSUES;

    // The board whose runs may use long shifts; any other week or location starts with the option off
    const [longShiftsKey, setLongShiftsKey] = useState<string | null>(null);
    if (longShiftsKey !== null && longShiftsKey !== boardKey) {
        setLongShiftsKey(null);
    }
    const useLongShifts = longShiftsKey === boardKey;

    const run = async () => {
        if (!locationId) return;
        // A result that arrives after the user moved to another week is dropped
        const key = boardKey;
        const setIssues = (next: EngineIssue[]) =>
            setShown(prev => (prev.key === key ? { key, issues: next } : prev));

        // Nothing to fill: point to the weekly template instead of running the engine
        if (!Object.values(demandMap).some(cell => cell.required_employees > 0)) {
            setIssues([{
                variant: 'info',
                title: 'לא הוגדר תקן לשבוע זה',
                message: 'הגדר כמה עובדים נדרשים בכל משמרת ובכל תפקיד בהגדרות אתר ← "תקן שבועי", או הוסף עמדות ישירות בלוח.',
            }]);
            return;
        }

        try {
            setIsGenerating(true);
            setIssues([]);
            const response = await generateAutoSchedule(locationId, startDate, freeze, useLongShifts);

            // The board keeps its assignments; explain why nothing was found. Every hard rule gives way
            // to "must work" marks, so only the time limit should fail a run; 'infeasible' is a guard
            if (response.status === 'FAILED') {
                setIssues([response.failure_reason === 'time_limit'
                    ? {
                        variant: 'error',
                        title: 'לא נמצא שיבוץ בזמן',
                        message: 'המנוע לא הספיק למצוא שיבוץ בזמן שהוקצב לו. נסה שוב, או הקל על חלק מהאילוצים.',
                    }
                    : {
                        variant: 'error',
                        title: 'לא נמצא שיבוץ אפשרי',
                        message: 'המערכת לא מצאה שיבוץ. נסה שוב, ואם זה חוזר פנה לתמיכה.',
                    }]);
                return;
            }

            onDraft(response.draft_assignments, key);

            // Total penalties; lower is better
            const score = `ציון קנסות: ${response.penalty_score ?? '—'} (נמוך יותר = טוב יותר). השיבוץ עדיין לא נשמר.`;
            const { breaks, gaps, covers, notes } = describeEngineResult(response, names, !!freeze);
            if (useLongShifts && gaps.length > 0 && covers.length === 0) {
                notes.push('לא נמצא זוג עובדים שיכול לכסות עמדה ריקה במשמרות ארוכות: צריך שניים שסימנו "משמרת ארוכה", אחד במשמרת שלפניה ואחד במשמרת שאחריה, באותו תפקיד.');
            }
            if (breaks.length > 0 || gaps.length > 0 || covers.length > 0 || notes.length > 0) {
                // Partial success the user must read: stays above the grid. The score goes on the first alert
                const shownIssues: EngineIssue[] = [];
                if (breaks.length > 0) {
                    shownIssues.push({ variant: 'error', title: 'השיבוץ כולל חריגות מהכללים או מהבקשות', message: score, items: breaks });
                }
                if (gaps.length > 0 || notes.length > 0) {
                    // The title counts the empty slots; their list stays folded until asked for
                    const missing = response.unfilled_slots.reduce((sum, slot) => sum + slot.missing, 0);
                    shownIssues.push({
                        variant: 'warning',
                        title: missing === 0 ? 'השיבוץ הושלם עם הערות'
                            : missing === 1 ? 'השיבוץ הושלם, אבל נשארה עמדה אחת ריקה'
                                : `השיבוץ הושלם, אבל נשארו ${missing} עמדות ריקות`,
                        ...(breaks.length > 0 ? {} : { message: score }),
                        ...(notes.length > 0 ? { items: notes } : {}),
                        ...(gaps.length > 0 ? { details: { label: 'פירוט העמדות הריקות', items: gaps } } : {}),
                    });
                }
                if (covers.length > 0) {
                    shownIssues.push({
                        variant: 'info',
                        title: covers.length === 1 ? 'עמדה אחת מכוסה במשמרות ארוכות' : `${covers.length} עמדות מכוסות במשמרות ארוכות`,
                        ...(shownIssues.length > 0 ? {} : { message: score }),
                        items: covers,
                    });
                }
                setIssues(shownIssues);
                return;
            }

            notify.success(response.status === 'OPTIMAL' ? 'נמצא שיבוץ אופטימלי' : 'נמצא שיבוץ תקין', score);
        } catch (error) {
            logError('Engine generation failed:', error);
            setIssues([{ variant: 'error', title: 'השיבוץ האוטומטי נכשל', message: toAppError(error).message }]);
        } finally {
            setIsGenerating(false);
        }
    };

    return {
        run,
        isGenerating,
        issues,
        dismissIssues: () => setShown({ key: boardKey, issues: [] }),
        useLongShifts,
        setUseLongShifts: (on: boolean) => setLongShiftsKey(on ? boardKey : null),
    };
}
