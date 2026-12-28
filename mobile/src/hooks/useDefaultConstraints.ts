// mobile/src/hooks/useDefaultConstraints.ts
import { useCallback, useEffect, useState } from 'react';
import { getDefaultConstraints, saveDefaultConstraints } from '../../api/constraints';
import { logError, toAppError } from '../../api/errors';
import type { AppError } from '../../api/errors';
import { notify } from '../lib/notify';
import { toggleInList, toggleLongInList, withoutBlocked } from '../lib/tapCycle';
import type { DefaultConstraint, DefaultLongShiftMark } from '../types';

interface UseDefaultConstraintsProps {
    employeeId: number | undefined;
    isManager: boolean;
}

/**
 * The employee's default week ("אילוצים קבועים"): the marks every week they haven't saved starts with.
 */
export const useDefaultConstraints = ({ employeeId, isManager }: UseDefaultConstraintsProps) => {
    const [defaults, setDefaults] = useState<DefaultConstraint[]>([]);
    // The cells the employee can usually work as a long (12-hour) shift
    const [longShifts, setLongShifts] = useState<DefaultLongShiftMark[]>([]);
    const [isLoading, setIsLoading] = useState<boolean>(false);
    // Saving replaces the whole default week, so a failed load blocks saving
    const [loadError, setLoadError] = useState<AppError | null>(null);
    const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
    // Bumped by reload() to fetch again
    const [reloadCount, setReloadCount] = useState(0);

    useEffect(() => {
        if (!employeeId) return;
        let isCurrent = true;

        const load = async () => {
            setIsLoading(true);
            setLoadError(null);
            setDefaults([]);
            setLongShifts([]);
            try {
                const response = await getDefaultConstraints(employeeId);
                if (!isCurrent) return;
                setDefaults(response.constraints);
                setLongShifts(response.long_shifts);
            } catch (err) {
                if (!isCurrent) return;
                logError('Failed to fetch default constraints', err);
                setLoadError(toAppError(err));
            } finally {
                if (isCurrent) setIsLoading(false);
            }
        };

        load();
        return () => {
            isCurrent = false;
        };
    }, [employeeId, reloadCount]);

    const reload = useCallback(() => setReloadCount(count => count + 1), []);

    /** Moves the cell (a board row on a day of the week) to its next mark. */
    const toggleDefault = useCallback((dayOfWeek: number, groupId: number) => {
        setDefaults(prev => toggleInList(
            prev,
            c => c.day_of_week === dayOfWeek && c.group_id === groupId,
            type => ({ group_id: groupId, day_of_week: dayOfWeek, constraint_type: type }),
            isManager
        ));
    }, [isManager]);

    /**
     * Turns the cell's "can work a long shift" mark on or off; its constraint stays. Not on a "cannot work"
     * cell. A cell that turns "cannot work" keeps the mark until the save, as on the week's board.
     */
    const toggleDefaultLongShift = useCallback((dayOfWeek: number, groupId: number) => {
        setLongShifts(prev => toggleLongInList(
            prev,
            defaults,
            (mark: { day_of_week: number; group_id: number }) => mark.day_of_week === dayOfWeek && mark.group_id === groupId,
            { group_id: groupId, day_of_week: dayOfWeek }
        ));
    }, [defaults]);

    /** Saves the default week and reports the result to the user. Returns true when saved. */
    const saveDefaults = async (): Promise<boolean> => {
        if (!employeeId || loadError || isLoading) return false;
        try {
            setIsSubmitting(true);
            const response = await saveDefaultConstraints(employeeId, {
                constraints: defaults,
                long_shifts: withoutBlocked(
                    longShifts, defaults, (a, b) => a.day_of_week === b.day_of_week && a.group_id === b.group_id
                ),
            });
            setDefaults(response.constraints);
            setLongShifts(response.long_shifts);
            notify.success('האילוצים הקבועים נשמרו');
            return true;
        } catch (err) {
            notify.error(err, 'שמירת האילוצים הקבועים נכשלה');
            return false;
        } finally {
            setIsSubmitting(false);
        }
    };

    return {
        defaults,
        longShifts,
        isLoading,
        loadError,
        isSubmitting,
        toggleDefault,
        toggleDefaultLongShift,
        saveDefaults,
        reload,
    };
};
