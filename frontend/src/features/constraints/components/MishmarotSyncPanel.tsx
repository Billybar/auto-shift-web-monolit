// src/features/constraints/components/MishmarotSyncPanel.tsx
import type { FormEvent } from 'react';
import { RefreshCw } from 'lucide-react';
import MishmarotDepartmentPicker from '@/components/mishmarot/MishmarotDepartmentPicker';
import MishmarotExtensionGate from '@/components/mishmarot/MishmarotExtensionGate';
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import { Input } from '@/components/ui/Input';
import type { MishmarotSync } from '@/features/constraints/hooks/useMishmarotSync';

export interface MishmarotSyncPanelProps {
    sync: MishmarotSync;
    onClose: () => void;
}

/** The "sync from Mishmarot" tab of the import modal: needs the browser extension, then syncs a week in one click. */
export default function MishmarotSyncPanel({ sync, onClose }: MishmarotSyncPanelProps) {
    const busy = sync.isSyncing || sync.mishmarot.isLoadingDepartments;

    const handleSync = async (e: FormEvent) => {
        e.preventDefault();
        // A clean sync closes the modal; anything the user should act on stays on screen
        if (await sync.sync()) onClose();
    };

    return (
        <div className="p-6">
            <MishmarotExtensionGate
                mishmarot={sync.mishmarot}
                unsupportedTitle="הסנכרון זמין רק ב-Chrome או ב-Edge במחשב"
                unsupportedHint='בדפדפן הזה אפשר לייבא דרך הלשונית "העלאת קובץ".'
            >
                <form onSubmit={handleSync} className="space-y-5">
                    {sync.error && <InlineAlert variant="error" title="הסנכרון נכשל">{sync.error}</InlineAlert>}

                    <p className="text-sm text-slate-600">
                        ודא שאתה מחובר ל-Mishmarot בדפדפן הזה. במהלך הסנכרון תיפתח לשונית לכמה שניות. אם מחוברת שם מחלקה אחרת,
                        הסנכרון יעבור למחלקה שבחרת ואז יחזור, ולכן עדיף לא לערוך ב-Mishmarot באותו זמן.
                    </p>

                    <MishmarotDepartmentPicker
                        mishmarot={sync.mishmarot}
                        disabled={busy}
                        withoutListHint="אפשר גם לסנכרן את המחלקה שמחוברת כרגע ב-Mishmarot."
                    />

                    <FormField label="תאריך תחילת שבוע (ראשון)" htmlFor="mishmarot-week-start">
                        <Input
                            id="mishmarot-week-start"
                            type="date"
                            value={sync.weekStart}
                            onChange={(e) => sync.setWeekStart(e.target.value)}
                            disabled={busy}
                            className="rounded-lg p-2.5"
                        />
                    </FormField>

                    <div className="flex justify-end gap-3 pt-4 border-t border-slate-100 mt-2">
                        <Button variant="secondary" onClick={onClose} disabled={sync.isSyncing} className="px-5 py-2.5">
                            ביטול
                        </Button>
                        <Button type="submit" loading={sync.isSyncing} disabled={busy} className="px-5 py-2.5 shadow-sm">
                            {sync.isSyncing ? 'מסנכרן מ-Mishmarot...' : (
                                <>
                                    <RefreshCw size={18} />
                                    סנכרן עכשיו
                                </>
                            )}
                        </Button>
                    </div>
                </form>
            </MishmarotExtensionGate>
        </div>
    );
}
