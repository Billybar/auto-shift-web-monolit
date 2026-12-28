// mobile/src/hooks/useWeeklyConstraints.ts
import { useState, useEffect, useCallback } from 'react';
import { getEmployeeConstraints, syncEmployeeConstraints } from '../../api/constraints';
import { logError, toAppError } from '../../api/errors';
import type { AppError } from '../../api/errors';
import { notify } from '../lib/notify';
import { addDays, upcomingSunday } from '../lib/dates';
import type { LongShiftMark, WeeklyConstraintCreate } from '../types';
import { toggleInList, toggleLongInList, withoutBlocked } from '../lib/tapCycle';

interface UseWeeklyConstraintsProps {
    employeeId: number | undefined;
    isManager: boolean;
}

export const useWeeklyConstraints = ({ employeeId, isManager }: UseWeeklyConstraintsProps) => {
    // --- State Management ---
    const [constraintsList, setConstraintsList] = useState<WeeklyConstraintCreate[]>([]);
    // The cells the employee can work as a long (12-hour) shift
    const [longShifts, setLongShifts] = useState<LongShiftMark[]>([]);
    const [note, setNoteState] = useState<string | null>(null);
    // True when the week isn't saved yet and shows the employee's default constraints
    const [usesDefaults, setUsesDefaults] = useState<boolean>(false);
    // True once the user changed something since the last load or save
    const [isDirty, setIsDirty] = useState<boolean>(false);
    const [isLoading, setIsLoading] = useState<boolean>(false);
    // Set when the week couldn't be loaded. The screen then hides the grid and blocks saving,
    // because saving replaces the whole week (an empty list would delete every constraint).
    const [loadError, setLoadError] = useState<AppError | null>(null);
    const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
    // Bumped by reload() to fetch the same week again
    const [reloadCount, setReloadCount] = useState(0);

    // Initialize syncStartDate to the upcoming Sunday
    const [syncStartDate, setSyncStartDate] = useState<string>(() => upcomingSunday());

    // Auto-calculate syncEndDate based on syncStartDate (6 days ahead)
    const syncEndDate = addDays(syncStartDate, 6);

    // --- Data Fetching ---
    useEffect(() => {
        if (!employeeId) return;
        // A response for a week the user already left must not land in the week now shown
        let isCurrent = true;

        const loadConstraints = async () => {
            setIsLoading(true);
            setLoadError(null);
            // Clear the previous week's data while fetching, so it can never be saved into this week
            setConstraintsList([]);
            setLongShifts([]);
            setNoteState(null);
            setUsesDefaults(false);
            setIsDirty(false);
            try {
                // CHANGED: The API now returns a wrapper object with 'constraints' and 'note'
                const responseData = await getEmployeeConstraints(employeeId, syncStartDate, syncEndDate);
                if (!isCurrent) return;

                // The API returns a constraint once per shift of its board row: keep one per row and date
                const mapped: WeeklyConstraintCreate[] = [];
                const seen = new Set<string>();
                responseData.constraints.forEach(c => {
                    const key = `${c.group_id}|${c.date}`;
                    if (seen.has(key)) return;
                    seen.add(key);
                    mapped.push({
                        employee_id: c.employee_id,
                        group_id: c.group_id,
                        date: c.date,
                        constraint_type: c.constraint_type
                    });
                });
                setConstraintsList(mapped);
                setLongShifts(responseData.long_shifts);
                setNoteState(responseData.note || null);
                setUsesDefaults(responseData.uses_defaults);
            } catch (err) {
                if (!isCurrent) return;
                logError('Failed to fetch constraints', err);
                setLoadError(toAppError(err));
            } finally {
                if (isCurrent) setIsLoading(false);
            }
        };

        loadConstraints();
        return () => {
            isCurrent = false;
        };
    }, [employeeId, syncStartDate, syncEndDate, reloadCount]);

    const reload = useCallback(() => setReloadCount(count => count + 1), []);

    // --- Helpers & Logic ---

    // Calculate the 7 days array based on the start date
    const weekDays = Array.from({ length: 7 }, (_, i) => addDays(syncStartDate, i));

    // Handle toggling the constraint state for a specific cell (a board row on a date)
    const toggleConstraint = useCallback((date: string, groupId: number) => {
        if (!employeeId) return;
        setIsDirty(true);
        setConstraintsList(prevList => toggleInList(
            prevList,
            c => c.date === date && c.group_id === groupId,
            type => ({ employee_id: employeeId, group_id: groupId, date, constraint_type: type }),
            isManager
        ));
    }, [employeeId, isManager]);

    /**
     * Turns the cell's "can work a long shift" mark on or off; its constraint stays. Not on a "cannot work"
     * cell. A cell that turns "cannot work" keeps the mark until the save, so tapping through it to
     * another mark doesn't lose it.
     */
    const toggleLongShift = useCallback((date: string, groupId: number) => {
        setIsDirty(true);
        setLongShifts(prev => toggleLongInList(
            prev,
            constraintsList,
            (mark: { date: string; group_id: number }) => mark.date === date && mark.group_id === groupId,
            { group_id: groupId, date }
        ));
    }, [constraintsList]);

    const setNote = useCallback((value: string | null) => {
        setIsDirty(true);
        setNoteState(value);
    }, []);

    // --- API Interactions ---
    /**
     * Saves the week and reports the result to the user. Returns true when saved.
     */
    const saveConstraints = async (): Promise<boolean> => {
        // Never save over a week that isn't (fully) loaded: the payload would replace it with an empty list
        if (!employeeId || loadError || isLoading) return false;
        try {
            setIsSubmitting(true);
            const savedLongShifts = withoutBlocked(
                longShifts, constraintsList, (a, b) => a.date === b.date && a.group_id === b.group_id
            );
            const payload = { constraints: constraintsList, note: note, long_shifts: savedLongShifts };
            await syncEmployeeConstraints(employeeId, syncStartDate, syncEndDate, payload);
            // Drop the marks that weren't saved, unless the user changed them meanwhile
            setLongShifts(current => (current === longShifts ? savedLongShifts : current));
            // The week is saved now: it keeps these marks even when the defaults change
            setUsesDefaults(false);
            setIsDirty(false);
            notify.success('האילוצים נשמרו');
            return true;
        } catch (err) {
            notify.error(err, 'שמירת האילוצים נכשלה');
            return false;
        } finally {
            setIsSubmitting(false);
        }
    };

    return {
        // State
        constraintsList,
        longShifts,
        note,
        usesDefaults,
        isDirty,
        syncStartDate,
        syncEndDate,
        isLoading,
        loadError,
        isSubmitting,
        weekDays,
        // Actions
        setNote,
        setSyncStartDate,
        toggleConstraint,
        toggleLongShift,
        saveConstraints,
        reload
    };
};
