// src/features/schedule/components/ExportToMishmarotModal.tsx
import type { FormEvent, ReactNode } from 'react';
import { ClipboardPen, Loader2, RefreshCw, Settings2, X } from 'lucide-react';

import MishmarotDepartmentPicker from '@/components/mishmarot/MishmarotDepartmentPicker';
import MishmarotExtensionGate from '@/components/mishmarot/MishmarotExtensionGate';
import Button from '@/components/ui/Button';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/Dialog';
import InlineAlert from '@/components/ui/InlineAlert';
import { type NameLookups, formatDayLabel, makeNameLookups } from '@/features/schedule/hooks/scheduleLabels';
import { type MishmarotExport, type MishmarotExportInput, useMishmarotExport } from '@/features/schedule/hooks/useMishmarotExport';
import type { ExportItem, NotPlacedReason, PlannedPlacement } from '@/lib/mishmarotExport';
import type { MishmarotFillStatus } from '@/lib/mishmarotExtension';
import type { Position } from '@/types';

export interface ExportToMishmarotModalProps extends MishmarotExportInput {
    positions: Position[];
    onClose: () => void;
}

const NOT_PLACED: Record<NotPlacedReason, string> = {
    no_mishmarot_id: 'לעובד אין מזהה Mishmarot בכרטיס העובד',
    not_on_board: 'מזהה ה-Mishmarot של העובד לא נמצא בסידור הזה',
    no_row: 'לא נבחרה למשמרת שורה ב-Mishmarot',
    busy: 'העובד כבר משובץ באותו יום ב-Mishmarot',
    no_free_place: 'אין מקום פנוי ב-Mishmarot',
};

const FILL_FAILURES: Record<Exclude<MishmarotFillStatus, 'added' | 'already'>, string> = {
    busy: 'העובד כבר משובץ שם באותו יום',
    taken: 'המקום נתפס בינתיים',
    missing: 'העובד או המשמרת כבר לא נמצאים בסידור',
    refused: 'Mishmarot לא קיבל את השיבוץ',
    unknown: 'לא ברור אם שובץ, בדוק בסידור',
    not_tried: 'לא נוסה',
};

/** One line of a list: who, when, which shift, and a remark. */
const describe = (item: ExportItem, names: NameLookups, remark?: string) => [
    names.employeeName(item.assignment.employee_id), formatDayLabel(item.assignment.date), item.shift.name, remark,
].filter(Boolean).join(' · ');

const describeNotPlaced = (item: ExportItem, names: NameLookups) =>
    describe(item, names, item.reason && NOT_PLACED[item.reason] + (item.reason === 'busy' ? ` (${item.rowName})` : ''));

const describeHours = (item: PlannedPlacement, names: NameLookups) =>
    describe(item, names, `ב-AutoShift: ${item.ownHours?.start}–${item.ownHours?.end}`);

/**
 * Exports the week's saved schedule to Mishmarot through the browser extension: reads its board, shows what
 * would be added, and fills the free places there. It never saves in Mishmarot: the user checks the board
 * and presses save. Mount it only while open.
 */
export default function ExportToMishmarotModal({ positions, onClose, ...input }: ExportToMishmarotModalProps) {
    const exporter = useMishmarotExport(input);
    const isBusy = exporter.isReading || exporter.isFilling;
    const names = makeNameLookups(
        input.shifts, positions, Object.fromEntries(input.employees.map(employee => [employee.id, employee])),
    );
    // By their number in Mishmarot, for those who are only there
    const nameOfNumber = (id: string) => {
        const employee = input.employees.find(({ mishmarot_id }) => mishmarot_id?.trim() === id);
        return employee ? names.employeeName(employee.id) : `עובד מס' ${id} ב-Mishmarot`;
    };

    return (
        <Dialog open onOpenChange={(open) => { if (!open && !isBusy) onClose(); }}>
            <DialogContent
                size="2xl"
                closeOnBackdrop={false}
                aria-describedby={undefined}
                className="p-0 rounded-2xl flex flex-col"
            >
                <div className="flex justify-between items-center p-5 border-b border-slate-100">
                    <DialogTitle className="text-slate-800 flex items-center gap-2">
                        <ClipboardPen className="text-blue-600" size={22} />
                        ייצוא הסידור ל-Mishmarot
                        <span className="text-sm font-normal text-slate-500">
                            (שבוע {new Date(`${input.weekStart}T00:00:00`).toLocaleDateString('he-IL')})
                        </span>
                    </DialogTitle>
                    <DialogClose
                        aria-label="סגירה"
                        disabled={isBusy}
                        className="text-slate-400 hover:text-slate-600 transition disabled:opacity-50"
                    >
                        <X size={20} />
                    </DialogClose>
                </div>

                <div className="p-6 space-y-5">
                    <MishmarotExtensionGate
                        mishmarot={exporter.mishmarot}
                        unsupportedTitle="הייצוא ל-Mishmarot זמין רק ב-Chrome או ב-Edge במחשב"
                    >
                        {exporter.isReading ? <Working label="קורא את הסידור מ-Mishmarot. נפתחה לשונית, והיא תיסגר מעצמה." />
                            : exporter.isFilling ? <Working label="ממלא את הסידור ב-Mishmarot. אל תסגור את הלשונית שנפתחה." />
                                : exporter.step === 'result' ? <ResultStep exporter={exporter} names={names} onClose={onClose} />
                                    : exporter.step === 'links' ? <LinksStep exporter={exporter} names={names} onClose={onClose} />
                                        : exporter.step === 'preview' ? (
                                            <PreviewStep exporter={exporter} names={names} nameOfNumber={nameOfNumber} onClose={onClose} />
                                        ) : <StartStep exporter={exporter} onClose={onClose} />}
                    </MishmarotExtensionGate>
                </div>
            </DialogContent>
        </Dialog>
    );
}

function Working({ label }: { label: string }) {
    return (
        <div className="py-10 flex flex-col items-center gap-3 text-slate-500" role="status">
            <Loader2 className="animate-spin" size={24} />
            <span className="text-sm">{label}</span>
        </div>
    );
}

function Footer({ children }: { children: ReactNode }) {
    return <div className="flex flex-wrap justify-end gap-3 pt-4 border-t border-slate-100">{children}</div>;
}

/** A list that may hold the whole week, so it scrolls. */
function ItemList({ title, items }: { title: string; items: string[] }) {
    if (items.length === 0) return null;
    return (
        <section aria-label={title} className="text-sm">
            <h3 className="font-semibold text-slate-700 mb-1">{title}</h3>
            <ul className="max-h-48 overflow-y-auto list-disc ps-5 space-y-0.5 text-slate-600">
                {items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}
            </ul>
        </section>
    );
}

interface StepProps {
    exporter: MishmarotExport;
    names: NameLookups;
    onClose: () => void;
}

/** The department, and the employee group when Mishmarot has several, then reads the board. */
function StartStep({ exporter, onClose }: Omit<StepProps, 'names'>) {
    const { mishmarot, groups } = exporter;
    const { isLoadingDepartments, needsDepartment } = mishmarot;

    return (
        <div className="space-y-5">
            {exporter.readError && (
                <InlineAlert variant="error" title="קריאת הסידור מ-Mishmarot נכשלה">{exporter.readError}</InlineAlert>
            )}

            <p className="text-sm text-slate-600">
                ודא שאתה מחובר ל-Mishmarot בדפדפן הזה. קודם AutoShift יקרא את הסידור שכבר נמצא שם ויציג מה יתווסף.
                שום דבר לא משתנה ב-Mishmarot בשלב הזה.
            </p>

            <MishmarotDepartmentPicker
                mishmarot={mishmarot}
                disabled={isLoadingDepartments}
                withoutListHint="אפשר גם לייצא למחלקה שמחוברת כרגע ב-Mishmarot."
            />

            {groups && (
                <div role="group" aria-label="קבוצת עובדים" className="space-y-2">
                    <p className="text-sm font-semibold text-slate-700">למחלקה יש כמה קבוצות עובדים. לאיזה סידור לייצא?</p>
                    <div className="flex flex-wrap gap-2">
                        {groups.map(({ id, name }) => (
                            <Button key={id} variant="outline" onClick={() => exporter.readGroup(id)}>{name}</Button>
                        ))}
                    </div>
                </div>
            )}

            <Footer>
                <Button variant="secondary" onClick={onClose}>ביטול</Button>
                {!groups && (
                    <Button onClick={exporter.read} disabled={isLoadingDepartments || needsDepartment}>
                        <RefreshCw size={16} />
                        קרא את הסידור מ-Mishmarot
                    </Button>
                )}
            </Footer>
        </div>
    );
}

/** Which rows of Mishmarot's board take each shift and role. */
function LinksStep({ exporter, names, onClose }: StepProps) {
    const handleSubmit = (e: FormEvent) => {
        e.preventDefault();
        exporter.saveLinks();
    };

    return (
        <form onSubmit={handleSubmit} className="space-y-4">
            <p className="text-sm text-slate-600">
                סמן לכל משמרת את השורות ב-Mishmarot שהיא ממלאת. משמרת בלי שורה לא תיוצא. הבחירה נשמרת בדפדפן הזה.
            </p>

            {exporter.choices.length === 0 ? (
                <InlineAlert variant="warning" title="אין מקומות לשיבוץ">בסידור של השבוע הזה ב-Mishmarot אין אף מקום לעובד.</InlineAlert>
            ) : (
                <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {exporter.roles.map(({ key, shift, positionId }) => {
                        const label = `${shift.name} · ${names.positionName(positionId)}`;
                        const picked = exporter.pickedLinks[key] ?? [];
                        return (
                            <li key={key}>
                                <fieldset className="p-3 space-y-1 text-sm">
                                    <legend className="contents font-semibold text-slate-800">
                                        {label} <span dir="ltr">({shift.start_time}–{shift.end_time})</span>
                                    </legend>
                                    {exporter.choices.map(choice => (
                                        <label key={choice.label} className="flex items-center gap-2 text-slate-600">
                                            <input
                                                type="checkbox"
                                                checked={choice.shiftIds.some(id => picked.includes(id))}
                                                onChange={() => exporter.toggleRows(key, choice.shiftIds)}
                                            />
                                            {choice.label}
                                        </label>
                                    ))}
                                </fieldset>
                            </li>
                        );
                    })}
                </ul>
            )}

            <Footer>
                <Button variant="secondary" onClick={exporter.cancelLinks ?? onClose}>
                    {exporter.cancelLinks ? 'חזרה' : 'ביטול'}
                </Button>
                <Button type="submit" disabled={exporter.choices.length === 0}>שמירה והמשך</Button>
            </Footer>
        </form>
    );
}

/** What the export would add, then the filling itself. */
function PreviewStep({ exporter, names, nameOfNumber, onClose }: StepProps & { nameOfNumber: (id: string) => string }) {
    const { plan } = exporter;
    if (!plan) return null;
    const { toAdd, already, notPlaced, boardOnly } = plan;

    return (
        <div className="space-y-4">
            {exporter.fillError && (
                <InlineAlert variant="error" title="מילוי הסידור נכשל">
                    {exporter.fillError} שום דבר לא נשמר ב-Mishmarot.
                </InlineAlert>
            )}

            <div className="flex flex-wrap gap-2 text-sm">
                <span className="px-3 py-1 rounded-full border font-medium bg-green-50 text-green-700 border-green-200">
                    יתווספו: {toAdd.length}
                </span>
                <span className="px-3 py-1 rounded-full border font-medium bg-slate-50 text-slate-600 border-slate-200">
                    כבר קיימים: {already.length}
                </span>
            </div>

            <ItemList title="יתווספו ב-Mishmarot" items={toAdd.map(item => describe(item, names))} />

            <HoursAlert items={toAdd} names={names} />
            {notPlaced.length > 0 && (
                <InlineAlert
                    variant="warning"
                    title={`${notPlaced.length} שיבוצים לא ייוצאו`}
                    items={notPlaced.map(item => describeNotPlaced(item, names))}
                >
                    {notPlaced.some(({ reason }) => reason === 'no_free_place')
                        && 'כשחסר מקום, הוסף אותו ב-Mishmarot, שמור שם, וקרא את הסידור שוב.'}
                </InlineAlert>
            )}
            {boardOnly.length > 0 && (
                <InlineAlert
                    variant="info"
                    title={`${boardOnly.length} שיבוצים קיימים רק ב-Mishmarot`}
                    items={boardOnly.map(({ employeeId, date, rowName }) =>
                        [nameOfNumber(employeeId), formatDayLabel(date), rowName].join(' · '))}
                >
                    הייצוא לא נוגע בהם.
                </InlineAlert>
            )}
            {toAdd.length === 0 && (
                <InlineAlert variant="info" title="אין מה להוסיף">
                    {notPlaced.length === 0 && 'כל הסידור השמור כבר נמצא ב-Mishmarot.'}
                </InlineAlert>
            )}
            {exporter.savesByItself && (
                <InlineAlert variant="warning" title="ב-Mishmarot פועלת שמירה אוטומטית">
                    הייצוא חסום, כי השינויים היו נשמרים לפני שבדקת אותם. כבה את השמירה האוטומטית וקרא את הסידור שוב.
                </InlineAlert>
            )}

            <p className="text-xs text-slate-500">
                הייצוא ממלא רק מקומות פנויים, ולא שומר ולא מפרסם. בסיום תיפתח הלשונית של Mishmarot: בדוק את הסידור ולחץ שם על שמירה.
            </p>

            <Footer>
                <Button variant="outline" onClick={exporter.editLinks} className="me-auto">
                    <Settings2 size={16} />
                    עריכת שיוך השורות
                </Button>
                <Button variant="outline" onClick={exporter.readAgain}>
                    <RefreshCw size={16} />
                    קרא שוב
                </Button>
                <Button variant="secondary" onClick={onClose}>ביטול</Button>
                <Button onClick={exporter.fill} disabled={toAdd.length === 0 || exporter.savesByItself}>
                    <ClipboardPen size={16} />
                    מלא ב-Mishmarot
                </Button>
            </Footer>
        </div>
    );
}

/** Those whose hours the user has to set in Mishmarot, since the export doesn't write hours. */
function HoursAlert({ items, names }: { items: PlannedPlacement[]; names: NameLookups }) {
    const own = items.filter(({ ownHours }) => ownHours !== null);
    if (own.length === 0) return null;
    return (
        <InlineAlert
            variant="warning"
            title={`${own.length} שיבוצים עם שעות שונות: עדכן אותן ב-Mishmarot`}
            items={own.map(item => describeHours(item, names))}
        >
            הייצוא לא משנה שעות. העובדים האלה מקבלים ב-Mishmarot את שעות השורה.
        </InlineAlert>
    );
}

/** What was filled. Nothing is saved yet, so it says what is left to do in Mishmarot. */
function ResultStep({ exporter, names, onClose }: StepProps) {
    const filled = exporter.filled ?? [];
    const added = filled.filter(({ status }) => status === 'added');
    const remarks = added.filter(({ message }) => message);
    const failed = filled.flatMap(item =>
        (item.status === 'added' || item.status === 'already' ? [] : [{ item, reason: FILL_FAILURES[item.status] }]));

    return (
        <div className="space-y-4">
            {added.length > 0 && (
                <InlineAlert variant="warning" title={`${added.length} שיבוצים מולאו ב-Mishmarot, ועדיין לא נשמרו`}>
                    עבור ללשונית של Mishmarot, בדוק את הסידור ולחץ שם על שמירה. סגירת הלשונית בלי לשמור מבטלת הכול.
                </InlineAlert>
            )}
            {failed.length > 0 && (
                <InlineAlert
                    variant={added.length > 0 ? 'warning' : 'error'}
                    title={`${failed.length} שיבוצים לא מולאו`}
                    items={failed.map(({ item, reason }) =>
                        describe(item, names, item.message ? `${reason}: ${item.message}` : reason))}
                />
            )}
            {remarks.length > 0 && (
                <InlineAlert
                    variant="warning"
                    title={`Mishmarot העיר על ${remarks.length} מהשיבוצים שמולאו`}
                    items={remarks.map(item => describe(item, names, item.message))}
                />
            )}
            <HoursAlert items={added} names={names} />
            <p className="text-xs text-slate-500">
                Mishmarot נשאר מחובר למחלקה של הייצוא. אם עבדת במחלקה אחרת, התחבר אליה שוב אחרי השמירה.
            </p>
            <Footer>
                <Button variant="outline" onClick={exporter.readAgain}>
                    <RefreshCw size={16} />
                    קרא שוב מ-Mishmarot
                </Button>
                <Button variant="secondary" onClick={onClose}>סגירה</Button>
            </Footer>
        </div>
    );
}
