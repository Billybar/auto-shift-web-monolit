// src/features/location-settings/LocationRulesEditor.tsx
import { Save, Undo2 } from 'lucide-react';

import Button from '@/components/ui/Button';
import InlineAlert from '@/components/ui/InlineAlert';
import Spinner from '@/components/ui/Spinner';
import LocationRulesForm, { RULES_EXPLANATION } from './LocationRulesForm';
import { useLocationRules } from './hooks/useLocationRules';

/** The "כללי שיבוץ" tab of site settings: the location's hard rules with a save bar. */
export default function LocationRulesEditor({ locationId }: { locationId: number }) {
    const { values, setRule, isDirty, discard, save, isLoading, loadError, reload, isSaving, saveError } =
        useLocationRules(locationId);

    if (loadError) {
        return (
            <InlineAlert variant="error" title="טעינת כללי השיבוץ נכשלה" action={{ label: 'נסה שוב', onClick: () => void reload() }}>
                {loadError.message}
            </InlineAlert>
        );
    }

    if (isLoading || !values) {
        return (
            <div className="flex justify-center py-10">
                <Spinner size="sm" />
            </div>
        );
    }

    return (
        <div className="space-y-4">
            <p className="text-sm text-slate-500">{RULES_EXPLANATION}</p>
            <LocationRulesForm values={values} onChange={setRule} disabled={isSaving} />

            {saveError && <InlineAlert variant="error" title="שמירת כללי השיבוץ נכשלה">{saveError}</InlineAlert>}

            <div className="flex justify-end gap-3">
                <Button variant="secondary" onClick={discard} disabled={!isDirty || isSaving}>
                    <Undo2 size={16} />
                    ביטול שינויים
                </Button>
                <Button variant="success" onClick={() => void save()} loading={isSaving} disabled={!isDirty}>
                    {!isSaving && <Save size={16} />}
                    {isSaving ? 'שומר...' : 'שמירה'}
                </Button>
            </div>
        </div>
    );
}
