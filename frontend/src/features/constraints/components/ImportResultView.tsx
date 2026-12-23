// src/features/constraints/components/ImportResultView.tsx
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import { sourceName } from '@/features/constraints/hooks/useImportConstraints';
import type { ImportConstraintsResult, MissingExternalEmployee } from '@/types';

export interface ImportResultViewProps {
    result: ImportConstraintsResult;
    // Where the constraints came from: an uploaded file, or the sync
    origin: 'file' | 'sync';
    onClose: () => void;
}

// "name (id)", or the id alone when the system gave no name
const describeMissing = ({ external_id, name }: MissingExternalEmployee): string =>
    name ? `${name} (${external_id})` : external_id;

/** An import that ran, but part of it couldn't be applied (unlinked employees, or nobody found). */
export default function ImportResultView({ result, origin, onClose }: ImportResultViewProps) {
    const source = sourceName(result.source);
    const from = origin === 'file' ? 'מהקובץ' : `מ-${source}`;

    return (
        <div className="p-6 space-y-4">
            {result.processed_employees_count > 0 && (
                <InlineAlert variant="success" title="האילוצים יובאו חלקית">
                    עודכנו אילוצים עבור {result.processed_employees_count} עובדים.
                </InlineAlert>
            )}

            {result.missing_employees.length > 0 ? (
                <InlineAlert
                    variant="warning"
                    title={`${result.missing_employees.length} עובדים ${from} לא יובאו`}
                    items={result.missing_employees.map(describeMissing)}
                >
                    העובדים הבאים לא מקושרים לאף עובד באתר זה. כדי לייבא אותם, הזן את מזהה ה-{source} בכרטיס העובד
                    (ניהול עובדים ← עריכה) והרץ את הייבוא שוב.
                </InlineAlert>
            ) : origin === 'file' ? (
                <InlineAlert variant="warning" title="לא נמצאו עובדים בקובץ">
                    ודא שבחרת את מקור הנתונים הנכון ושזה קובץ האילוצים השבועי שיוצא מ-{source}.
                </InlineAlert>
            ) : (
                <InlineAlert variant="warning" title={`לא נמצאו עובדים ב-${source}`}>
                    ביחידה שנבחרה אין עובדים בשבוע הזה. ודא שבחרת את היחידה הנכונה.
                </InlineAlert>
            )}

            <div className="flex justify-end pt-4 border-t border-slate-100">
                <Button variant="secondary" onClick={onClose} className="px-5 py-2.5">
                    סגירה
                </Button>
            </div>
        </div>
    );
}
