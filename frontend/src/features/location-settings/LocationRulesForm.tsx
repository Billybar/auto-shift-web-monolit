// src/features/location-settings/LocationRulesForm.tsx
import { useId } from 'react';

import FormField from '@/components/ui/FormField';
import { Select } from '@/components/ui/Input';
import type { WorkStreakScope } from '@/types';
import type { RuleValues } from './hooks/useLocationRules';

const WORK_STREAK_OPTIONS: { value: WorkStreakScope; label: string; hint: string }[] = [
    {
        value: 'rolling',
        label: 'כולל סוף השבוע הקודם',
        hint: 'ימי עבודה ברצף מסוף השבוע הקודם נספרים: מי שעבד בסופו יקבל יום חופש מוקדם יותר השבוע.',
    },
    {
        value: 'week',
        label: 'השבוע הנוכחי בלבד',
        hint: 'נספרים רק ימי השבוע הנוכחי (ראשון עד שבת). בין שני שבועות אפשר להגיע ליותר מ-6 ימים ברצף.',
    },
];

// The Select's values for limit_weekend_streak
const WEEKEND_OPTIONS = [
    { value: 'off', label: 'ללא הגבלה' },
    { value: 'on', label: 'עד 3 סופי שבוע ברצף' },
];
const WEEKEND_HINT = 'סוף שבוע: שישי ערב ולילה, שבת בוקר וערב. משמרת אחת מהן נחשבת סוף שבוע עבודה. '
    + 'נספרים גם סופי השבוע הקודמים. אילוץ "חייב" גובר על הכלל.';

interface LocationRulesFormProps {
    values: RuleValues;
    onChange: <K extends keyof RuleValues>(key: K, value: RuleValues[K]) => void;
    disabled?: boolean;
}

/**
 * The location's hard scheduling rules, one field per rule. A new rule is one more FormField here.
 * Only renders and reports changes; the site settings tab and the schedule page's modal hold the state.
 */
export default function LocationRulesForm({ values, onChange, disabled }: LocationRulesFormProps) {
    const id = useId();
    const streakId = `${id}-work-streak`;
    const streakHint = WORK_STREAK_OPTIONS.find(o => o.value === values.work_streak_scope)?.hint;
    const weekendId = `${id}-weekend-streak`;

    return (
        <div className="space-y-4">
            <p className="text-sm text-slate-500">
                כללים קשיחים: השיבוץ האוטומטי לא יפר אותם, ובדיקת הלוח מסמנת כל הפרה.
                שינוי חל מהשיבוץ והבדיקה הבאים; לוחות שכבר נשמרו לא משתנים.
            </p>
            <FormField label="רצף ימי עבודה (עד 6 ימים ברצף)" htmlFor={streakId} hint={streakHint}>
                <Select
                    id={streakId}
                    value={values.work_streak_scope}
                    onChange={(e) => onChange('work_streak_scope', e.target.value as WorkStreakScope)}
                    disabled={disabled}
                    className="max-w-xs"
                >
                    {WORK_STREAK_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
            </FormField>
            <FormField label="סופי שבוע ברצף" htmlFor={weekendId} hint={WEEKEND_HINT}>
                <Select
                    id={weekendId}
                    value={values.limit_weekend_streak ? 'on' : 'off'}
                    onChange={(e) => onChange('limit_weekend_streak', e.target.value === 'on')}
                    disabled={disabled}
                    className="max-w-xs"
                >
                    {WEEKEND_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                </Select>
            </FormField>
        </div>
    );
}
