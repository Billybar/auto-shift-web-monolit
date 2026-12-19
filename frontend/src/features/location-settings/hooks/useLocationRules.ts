// src/features/location-settings/hooks/useLocationRules.ts
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { logError, toAppError } from '@/api/errors';
import { updateLocationRules } from '@/api/locations';
import { locationRulesQuery } from '@/api/queries';
import { loadStatus } from '@/api/query';
import { notify } from '@/lib/notify';
import type { LocationRules } from '@/types';

/** The editable part of the rules: one field per rule. */
export type RuleValues = Pick<LocationRules, 'work_streak_scope' | 'limit_weekend_streak'>;

const toValues = (rules: LocationRules): RuleValues => ({
    work_streak_scope: rules.work_streak_scope,
    limit_weekend_streak: rules.limit_weekend_streak,
});

/**
 * The location's hard scheduling rules, edited as a draft on top of the saved ones. Used by the site
 * settings tab and by the schedule page's modal, which share one cached copy.
 * `values` is null until the rules load, so the form never shows or saves values that aren't real.
 */
export function useLocationRules(locationId: number | null) {
    const queryClient = useQueryClient();
    const query = useQuery(locationRulesQuery(locationId));
    const saved = query.data ? toValues(query.data) : null;

    // Tagged with its location, so another location never shows these edits
    const [draft, setDraft] = useState<{ locationId: number | null; values: RuleValues } | null>(null);
    const values = draft?.locationId === locationId ? draft.values : saved;

    const isDirty = !!saved && !!values && (Object.keys(saved) as (keyof RuleValues)[]).some(k => saved[k] !== values[k]);

    const setRule = <K extends keyof RuleValues>(key: K, value: RuleValues[K]) => {
        if (!values) return;
        setDraft({ locationId, values: { ...values, [key]: value } });
    };

    const saveMutation = useMutation({
        mutationFn: (v: { locationId: number; values: RuleValues }) => updateLocationRules(v.locationId, v.values),
        onSuccess: (updated, v) => {
            queryClient.setQueryData(locationRulesQuery(v.locationId).queryKey, updated);
            notify.success('כללי השיבוץ נשמרו');
        },
        onError: (error) => logError('Failed to save location rules:', error),
    });

    /** Drops the edits, and the last save's error with them. */
    const discard = () => {
        setDraft(null);
        saveMutation.reset();
    };

    /** Saves the edited rules. Returns false on failure; `saveError` then says why. */
    const save = async (): Promise<boolean> => {
        if (!locationId || !values) return false;
        try {
            await saveMutation.mutateAsync({ locationId, values });
        } catch {
            return false;
        }
        // Edits made while saving stay unsaved
        setDraft(current => (current?.values === values ? null : current));
        return true;
    };

    return {
        values,
        setRule,
        isDirty,
        discard,
        save,
        reload: query.refetch,
        ...loadStatus(query),
        isSaving: saveMutation.isPending,
        saveError: saveMutation.error ? toAppError(saveMutation.error).message : null,
    };
}
