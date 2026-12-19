// src/features/schedule/LocationRulesModal.tsx
import { useState, type FormEvent } from 'react';
import { Info, X } from 'lucide-react';

import Button from '@/components/ui/Button';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/Dialog';
import InlineAlert from '@/components/ui/InlineAlert';
import Spinner from '@/components/ui/Spinner';
import LocationRulesForm, { RULES_EXPLANATION } from '@/features/location-settings/LocationRulesForm';
import { useLocationRules } from '@/features/location-settings/hooks/useLocationRules';

interface LocationRulesModalProps {
    locationId: number;
    onClose: () => void;
    // After a save: the last schedule check may no longer match the rules
    onSaved: () => void;
}

/**
 * The location's hard scheduling rules (as in site settings), opened from the schedule page so the
 * board's unsaved draft stays. Closing drops the unsaved rule edits.
 */
export default function LocationRulesModal({ locationId, onClose, onSaved }: LocationRulesModalProps) {
    const { values, setRule, isDirty, save, isLoading, loadError, reload, isSaving, saveError } = useLocationRules(locationId);
    const [showExplanation, setShowExplanation] = useState(false);

    const close = () => {
        if (!isSaving) onClose();
    };

    const submit = async (e: FormEvent) => {
        e.preventDefault();
        if (await save()) {
            onSaved();
            onClose();
        }
    };

    return (
        <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
            <DialogContent size="lg" closeOnBackdrop={false} aria-describedby={undefined}>
                <DialogClose
                    aria-label="סגירה"
                    disabled={isSaving}
                    className="absolute top-4 left-4 text-slate-400 hover:text-slate-600 transition disabled:opacity-50"
                >
                    <X size={24} />
                </DialogClose>
                <div className="mb-4">
                    <div className="flex items-center gap-3">
                        <DialogTitle className="text-slate-800">כללי שיבוץ</DialogTitle>
                        <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setShowExplanation((open) => !open)}
                            aria-expanded={showExplanation}
                            className="gap-1 px-1.5 py-0.5"
                        >
                            <Info size={16} />
                            הסבר
                        </Button>
                    </div>
                    {showExplanation && <p className="text-sm text-slate-500 mt-1">{RULES_EXPLANATION}</p>}
                </div>

                {loadError ? (
                    <InlineAlert variant="error" title="טעינת כללי השיבוץ נכשלה" action={{ label: 'נסה שוב', onClick: () => void reload() }}>
                        {loadError.message}
                    </InlineAlert>
                ) : isLoading || !values ? (
                    <div className="flex justify-center py-10">
                        <Spinner size="sm" />
                    </div>
                ) : (
                    <form onSubmit={submit} className="space-y-4">
                        <LocationRulesForm values={values} onChange={setRule} disabled={isSaving} />

                        {saveError && <InlineAlert variant="error" title="שמירת כללי השיבוץ נכשלה">{saveError}</InlineAlert>}

                        <div className="flex justify-end gap-3">
                            <Button variant="secondary" onClick={close} disabled={isSaving}>ביטול</Button>
                            <Button type="submit" loading={isSaving} disabled={!isDirty}>שמירה</Button>
                        </div>
                    </form>
                )}
            </DialogContent>
        </Dialog>
    );
}
