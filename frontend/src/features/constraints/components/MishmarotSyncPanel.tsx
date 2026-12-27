// src/features/constraints/components/MishmarotSyncPanel.tsx
import type { FormEvent } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import { Input, Select } from '@/components/ui/Input';
import type { MishmarotSync } from '@/features/constraints/hooks/useMishmarotSync';
import { MISHMAROT_EXTENSION_URL } from '@/lib/mishmarotExtension';

export interface MishmarotSyncPanelProps {
    sync: MishmarotSync;
    onClose: () => void;
}

/** The "sync from Mishmarot" tab of the import modal: needs the browser extension, then syncs a week in one click. */
export default function MishmarotSyncPanel({ sync, onClose }: MishmarotSyncPanelProps) {
    if (!sync.isSupported) {
        return (
            <div className="p-6">
                <InlineAlert variant="info" title="הסנכרון זמין רק ב-Chrome או ב-Edge במחשב">
                    בדפדפן הזה אפשר לייבא דרך הלשונית "העלאת קובץ".
                </InlineAlert>
            </div>
        );
    }

    if (sync.isChecking) {
        return (
            <div className="p-10 flex justify-center text-slate-400" role="status" aria-label="טוען">
                <Loader2 className="animate-spin" size={24} />
            </div>
        );
    }

    if (!sync.isInstalled) {
        return (
            <div className="p-6">
                <InlineAlert
                    variant="info"
                    title="נדרש התוסף של AutoShift לדפדפן"
                    action={{ label: 'בדוק שוב', onClick: sync.checkAgain }}
                >
                    <p>
                        התוסף קורא את דף האילוצים מתוך ה-Mishmarot שאתה כבר מחובר אליו, בלי סיסמה ובלי לשמור קבצים.
                        אחרי ההתקנה, רענן את הדף.
                    </p>
                    {MISHMAROT_EXTENSION_URL && (
                        <a href={MISHMAROT_EXTENSION_URL} target="_blank" rel="noreferrer" className="font-semibold underline">
                            להתקנת התוסף
                        </a>
                    )}
                </InlineAlert>
            </div>
        );
    }

    const busy = sync.isSyncing || sync.isLoadingDepartments;

    const handleSync = async (e: FormEvent) => {
        e.preventDefault();
        // A clean sync closes the modal; anything the user should act on stays on screen
        if (await sync.sync()) onClose();
    };

    return (
        <form onSubmit={handleSync} className="p-6 space-y-5">
            {sync.error && <InlineAlert variant="error" title="הסנכרון נכשל">{sync.error}</InlineAlert>}

            <p className="text-sm text-slate-600">
                ודא שאתה מחובר ל-Mishmarot בדפדפן הזה. במהלך הסנכרון תיפתח לשונית לכמה שניות. אם מחוברת שם מחלקה אחרת,
                הסנכרון יעבור למחלקה שבחרת ואז יחזור, ולכן עדיף לא לערוך ב-Mishmarot באותו זמן.
            </p>

            {/* The department */}
            {sync.departmentsError && !sync.isLoadingDepartments && (
                <InlineAlert
                    variant="warning"
                    title="טעינת המחלקות מ-Mishmarot נכשלה"
                    action={{ label: 'נסה שוב', onClick: sync.reloadDepartments }}
                >
                    {sync.departmentsError}
                    {sync.departments.length === 0 && ' אפשר גם לסנכרן את המחלקה שמחוברת כרגע ב-Mishmarot.'}
                </InlineAlert>
            )}
            {(sync.departments.length > 0 || sync.isLoadingDepartments) && (
                <FormField
                    label="מחלקה ב-Mishmarot"
                    htmlFor="mishmarot-department"
                    hint="הבחירה נשמרת לאתר הזה בדפדפן הזה."
                >
                    <Select
                        id="mishmarot-department"
                        value={sync.departmentId}
                        onChange={(e) => sync.chooseDepartment(e.target.value)}
                        disabled={busy}
                        className="rounded-lg p-2.5"
                    >
                        <option value="" disabled>{sync.isLoadingDepartments ? 'טוען מחלקות...' : 'בחר מחלקה'}</option>
                        {sync.departments.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
                    </Select>
                    <Button variant="link" size="sm" onClick={sync.reloadDepartments} disabled={busy}>
                        רענן את רשימת המחלקות
                    </Button>
                </FormField>
            )}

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
    );
}
