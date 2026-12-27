// src/features/constraints/components/ImportResultView.tsx
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import { sourceName } from '@/features/constraints/hooks/useImportConstraints';
import type { ImportConstraintsResult, MissingExternalEmployee, NoConstraintsEmployee } from '@/types';

export interface ImportResultViewProps {
    result: ImportConstraintsResult;
    // Where the constraints came from: an uploaded file, or a sync
    origin: 'file' | 'sync' | 'mishmarot';
    onClose: () => void;
}

// "name (id)", or the id alone when the system gave no name
const describeMissing = ({ external_id, name }: MissingExternalEmployee): string =>
    name ? `${name} (${external_id})` : external_id;

const describeNoConstraints = ({ employee_id, name }: NoConstraintsEmployee): string =>
    name ?? `עובד #${employee_id}`;

/**
 * An import the user must read: part of it couldn't be applied (unlinked employees, or nobody found),
 * or some employees came in with no constraint at all.
 */
export default function ImportResultView({ result, origin, onClose }: ImportResultViewProps) {
    const source = sourceName(result.source);
    const from = origin === 'file' ? 'מהקובץ' : `מ-${source}`;
    const processed = result.processed_employees_count > 0;
    const missing = result.missing_employees.length > 0;
    const noConstraints = result.no_constraints_employees;

    return (
        <div className="p-6 space-y-4">
            {processed && (
                <InlineAlert variant="success" title={missing ? 'האילוצים יובאו חלקית' : 'האילוצים יובאו'}>
                    עודכנו אילוצים עבור {result.processed_employees_count} עובדים.
                </InlineAlert>
            )}

            {result.department && (
                <p className="text-sm text-slate-600">
                    המחלקה שהוצגה ב-{source}: <span className="font-semibold">{result.department}</span>
                </p>
            )}

            {result.unrecognized_cells > 0 && (
                <InlineAlert variant="warning" title={`${result.unrecognized_cells} סימונים לא זוהו ולא יובאו`}>
                    ייתכן שמדובר בחופשה או ביום מיוחד. השווה את לוח האילוצים לדף ב-{source} והשלם ידנית את מה שחסר.
                </InlineAlert>
            )}

            {noConstraints.length > 0 && (
                <InlineAlert
                    variant="info"
                    title={`${noConstraints.length} עובדים ללא אילוצים בשבוע זה`}
                    items={noConstraints.map(describeNoConstraints)}
                >
                    לא סומן להם אף אילוץ ב-{source}. ייתכן שלא הגישו אילוצים.
                </InlineAlert>
            )}

            {missing ? (
                <InlineAlert
                    variant="warning"
                    title={`${result.missing_employees.length} עובדים ${from} לא יובאו`}
                    items={result.missing_employees.map(describeMissing)}
                >
                    העובדים הבאים לא מקושרים לאף עובד באתר זה. כדי לייבא אותם, הזן את מזהה ה-{source} בכרטיס העובד
                    (ניהול עובדים ← עריכה) והרץ את הייבוא שוב.
                </InlineAlert>
            ) : processed ? null : origin === 'file' ? (
                <InlineAlert variant="warning" title="לא נמצאו עובדים בקובץ">
                    ודא שבחרת את מקור הנתונים הנכון ושזה קובץ האילוצים השבועי שיוצא מ-{source}.
                </InlineAlert>
            ) : (
                <InlineAlert variant="warning" title={`לא נמצאו עובדים ב-${source}`}>
                    {origin === 'mishmarot' ? 'במחלקה שנבחרה' : 'ביחידה שנבחרה'} אין עובדים בשבוע הזה. ודא שבחרת את {origin === 'mishmarot' ? 'המחלקה' : 'היחידה'} הנכונה.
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
