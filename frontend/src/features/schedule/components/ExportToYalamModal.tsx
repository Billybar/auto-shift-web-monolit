// src/features/schedule/components/ExportToYalamModal.tsx
import type { FormEvent, ReactNode } from 'react';
import { Loader2, Plus, Send, Settings2, Trash2, X } from 'lucide-react';

import type { AppError } from '@/api/errors';
import { sendYalamCode } from '@/api/externalAccounts';
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import IconButton from '@/components/ui/IconButton';
import InlineAlert from '@/components/ui/InlineAlert';
import { Select } from '@/components/ui/Input';
import { Dialog, DialogClose, DialogContent, DialogTitle } from '@/components/ui/Dialog';
import YalamCodeForm from '@/components/yalam/YalamCodeForm';
import { type YalamExport, useYalamExport } from '@/features/schedule/hooks/useYalamExport';
import { unitKey, unitLabel } from '@/lib/yalamUnits';
import type { Position, ShiftDefinition, YalamExportItem, YalamExportResult, YalamExportSkipReason, YalamPost } from '@/types';

export interface ExportToYalamModalProps {
    locationId: number;
    // The week's Sunday, "YYYY-MM-DD"
    weekStart: string;
    shifts: ShiftDefinition[];
    positions: Position[];
    onClose: () => void;
}

const SKIP_REASONS: Record<YalamExportSkipReason, string> = {
    not_linked: 'המשמרת לא משויכת לאף עמדה',
    no_yalam_code: 'לעובד אין מזהה Yalam בכרטיס העובד',
    not_in_yalam_unit: 'מזהה ה-Yalam של העובד לא נמצא ביחידה',
    invalid_hours: 'שעות המשמרת לא תקינות',
    no_cell_that_day: 'העמדה לא מאוישת ביום הזה ב-Yalam',
    no_free_slot: 'אין מקום פנוי בעמדה ביום הזה',
    absent: 'העובד מסומן כנעדר ביום הזה ב-Yalam',
};

// Errors whose fix is in the Yalam connection of the constraints import
const CONNECTION_CODES = new Set(['external_account_missing', 'external_login_failed']);

const formatDay = (date: string) =>
    new Date(`${date}T00:00:00`).toLocaleDateString('he-IL', { weekday: 'short', day: 'numeric', month: 'numeric' });

const hours = (start: string, end: string) => `${start}–${end}`;

/** One line of an item list: who, when, where and the hours. */
const describeItem = (item: YalamExportItem, extra?: string) =>
    [item.employee_name, formatDay(item.date), item.yalam_site_name, hours(item.start, item.end), extra]
        .filter(Boolean)
        .join(' · ');

const describeUpdate = (item: YalamExportItem) =>
    describeItem(item, item.yalam_start && item.yalam_end ? `כעת ב-Yalam: ${hours(item.yalam_start, item.yalam_end)}` : undefined);

const describeSkip = (item: YalamExportItem) =>
    [item.employee_name, formatDay(item.date), item.reason ? SKIP_REASONS[item.reason] : item.detail]
        .filter(Boolean)
        .join(' · ');

/** A shift of an employee the unit doesn't have: on a location that spans several units, theirs is another. */
const isOtherUnit = (item: YalamExportItem) => item.reason === 'not_in_yalam_unit';

const describeWarning = (item: YalamExportItem) => describeItem(item, item.detail || undefined);

/**
 * Exports the week's saved schedule to Yalam's draft, in the Yalam unit picked at the top (saved on the
 * site, shared with the constraints sync): first which shift each Yalam post holds (shown while none of
 * the unit's posts has one, or on request), then a preview of what changes, then the export. Never
 * removes a shift from Yalam and never publishes there. Mount it only while open.
 */
export default function ExportToYalamModal({ locationId, weekStart, shifts, positions, onClose }: ExportToYalamModalProps) {
    const exporter = useYalamExport(locationId, weekStart);
    const isBusy = exporter.isSavingLinks || exporter.isApplying;

    const handleApply = async () => {
        if (await exporter.apply()) onClose();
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
                        <Send className="text-blue-600" size={22} />
                        ייצוא הסידור ל-Yalam
                        <span className="text-sm font-normal text-slate-500">
                            (שבוע {new Date(`${weekStart}T00:00:00`).toLocaleDateString('he-IL')})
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
                    {exporter.needsCode ? (
                        <YalamCodeForm sendCode={sendYalamCode} onSignedIn={exporter.handleSignedIn} onCancel={onClose} />
                    ) : (
                        <>
                            {exporter.unitsLoadError ? (
                                <ErrorAlert title="טעינת היחידות מ-Yalam נכשלה" error={exporter.unitsLoadError} onRetry={exporter.reloadUnits} />
                            ) : (
                                <UnitPicker exporter={exporter} disabled={isBusy || exporter.isReadingYalam} />
                            )}

                            {exporter.unitsLoadError ? null : exporter.isLoadingLinks || exporter.isLoadingUnits ? (
                                <Spinner label="טוען..." />
                            ) : exporter.linksLoadError ? (
                                <ErrorAlert title="טעינת שיוך העמדות נכשלה" error={exporter.linksLoadError} onRetry={exporter.reloadLinks} />
                            ) : exporter.units.length === 0 ? (
                                <InlineAlert variant="info" title="אין יחידות ב-Yalam">חשבון ה-Yalam המחובר לא רואה אף יחידה.</InlineAlert>
                            ) : !exporter.selectedUnitKey ? (
                                <InlineAlert variant="info" title="בחר יחידה">בחר את היחידה ב-Yalam שאליה לייצא את הסידור.</InlineAlert>
                            ) : exporter.result ? (
                                <ExportResultView result={exporter.result} onBack={exporter.backToPreview} onClose={onClose} />
                            ) : exporter.step === 'links' ? (
                                <LinksStep exporter={exporter} shifts={shifts} positions={positions} onClose={onClose} />
                            ) : (
                                <PreviewStep exporter={exporter} onApply={() => void handleApply()} onClose={onClose} />
                            )}
                        </>
                    )}
                </div>
            </DialogContent>
        </Dialog>
    );
}

function Spinner({ label }: { label: string }) {
    return (
        <div className="py-10 flex flex-col items-center gap-3 text-slate-500" role="status">
            <Loader2 className="animate-spin" size={24} />
            <span className="text-sm">{label}</span>
        </div>
    );
}

/** A failed call to the server or to Yalam, with the way to fix a missing connection. */
function ErrorAlert({ title, error, onRetry }: { title: string; error: AppError; onRetry?: () => void }) {
    return (
        <InlineAlert variant="error" title={title} action={onRetry && { label: 'נסה שוב', onClick: onRetry }}>
            {error.message}
            {error.code && CONNECTION_CODES.has(error.code) && (
                <p className="mt-1">החיבור ל-Yalam נקבע בדף האילוצים: ייבוא אילוצים ← סנכרון מ-Yalam.</p>
            )}
        </InlineAlert>
    );
}

/** The Yalam unit to export to. A site that spans several units exports to each in turn. */
function UnitPicker({ exporter, disabled }: { exporter: YalamExport; disabled: boolean }) {
    return (
        <FormField label="יחידה ב-Yalam" htmlFor="yalam-export-unit" hint="היחידה נשמרת לאתר ומשותפת לייבוא האילוצים.">
            <Select
                id="yalam-export-unit"
                value={exporter.selectedUnitKey}
                onChange={(e) => exporter.chooseUnit(e.target.value)}
                disabled={disabled || exporter.isLoadingUnits}
                className="rounded-lg p-2.5"
            >
                <option value="" disabled>{exporter.isLoadingUnits ? 'טוען יחידות...' : 'בחר יחידה'}</option>
                {exporter.units.map(unit => (
                    <option key={unitKey(unit)} value={unitKey(unit)}>{unitLabel(unit, exporter.units)}</option>
                ))}
            </Select>
        </FormField>
    );
}

function Footer({ children }: { children: ReactNode }) {
    return <div className="flex flex-wrap justify-end gap-3 pt-4 border-t border-slate-100">{children}</div>;
}

interface LinksStepProps {
    exporter: YalamExport;
    shifts: ShiftDefinition[];
    positions: Position[];
    onClose: () => void;
}

/** Which of the location's shifts (and optionally which role) each Yalam post holds. */
function LinksStep({ exporter, shifts, positions, onClose }: LinksStepProps) {
    const activePositions = positions.filter(p => p.is_active);
    const busy = exporter.isSavingLinks;

    const handleSubmit = (e: FormEvent) => {
        e.preventDefault();
        void exporter.saveLinks();
    };

    if (exporter.isLoadingPosts) return <Spinner label="טוען את העמדות מ-Yalam..." />;
    if (exporter.postsLoadError) {
        return <ErrorAlert title="טעינת העמדות מ-Yalam נכשלה" error={exporter.postsLoadError} onRetry={exporter.reloadPosts} />;
    }

    return (
        <form onSubmit={handleSubmit} className="space-y-4">
            {exporter.saveLinksError && (
                <InlineAlert variant="error" title="שמירת השיוך נכשלה">{exporter.saveLinksError.message}</InlineAlert>
            )}

            <p className="text-sm text-slate-600">
                בחר לכל עמדה ב-Yalam את המשמרת שממלאת אותה. עמדה בלי משמרת לא תשתנה בייצוא.
                השיוך נשמר לאתר, ובפעם הבאה הייצוא יתחיל ישר מהתצוגה המקדימה.
            </p>

            {exporter.posts.length === 0 ? (
                <InlineAlert variant="info" title="אין עמדות ב-Yalam">
                    ביחידה של האתר ב-Yalam אין עמדות בשבוע הזה.
                </InlineAlert>
            ) : (
                <ul className="divide-y divide-slate-100 rounded-lg border border-slate-200">
                    {exporter.posts.map(post => (
                        <PostRow
                            key={post.site_id}
                            post={post}
                            exporter={exporter}
                            shifts={shifts}
                            positions={activePositions}
                            disabled={busy}
                        />
                    ))}
                </ul>
            )}

            <Footer>
                <Button variant="secondary" onClick={exporter.hasUnitLinks ? exporter.backToPreview : onClose} disabled={busy}>
                    {exporter.hasUnitLinks ? 'חזרה' : 'ביטול'}
                </Button>
                <Button type="submit" loading={busy} disabled={exporter.posts.length === 0}>
                    {busy ? 'שומר...' : 'שמירה והמשך'}
                </Button>
            </Footer>
        </form>
    );
}

interface PostRowProps {
    post: YalamPost;
    exporter: YalamExport;
    shifts: ShiftDefinition[];
    positions: Position[];
    disabled: boolean;
}

function PostRow({ post, exporter, shifts, positions, disabled }: PostRowProps) {
    const entries = exporter.entriesOf(post);

    return (
        <li className="p-3 space-y-2">
            <div className="flex flex-wrap items-baseline gap-x-3 text-sm">
                <span className="font-semibold text-slate-800">{post.name}</span>
                <span className="text-slate-500" dir="ltr">{hours(post.standard_start, post.standard_end)}</span>
                {post.slots > 1 && <span className="text-slate-500">{post.slots} עובדים</span>}
            </div>
            {entries.map((entry, index) => (
                <div key={index} className="flex items-center gap-2">
                    <Select
                        aria-label={`משמרת לעמדה ${post.name}`}
                        value={entry.shiftId}
                        onChange={(e) => exporter.setEntry(post, index, { shiftId: e.target.value ? Number(e.target.value) : '' })}
                        disabled={disabled}
                        className="flex-1"
                    >
                        <option value="">לא לייצא</option>
                        {shifts.map(shift => (
                            <option key={shift.id} value={shift.id}>
                                {shift.name} ({hours(shift.start_time, shift.end_time)})
                            </option>
                        ))}
                    </Select>
                    <Select
                        aria-label={`תפקיד לעמדה ${post.name}`}
                        value={entry.positionId}
                        onChange={(e) => exporter.setEntry(post, index, { positionId: e.target.value ? Number(e.target.value) : '' })}
                        disabled={disabled || entry.shiftId === ''}
                        className="flex-1"
                    >
                        <option value="">כל התפקידים</option>
                        {positions.map(position => (
                            <option key={position.id} value={position.id}>{position.name}</option>
                        ))}
                    </Select>
                    {entries.length > 1 && (
                        <IconButton label="הסרת המשמרת מהעמדה" onClick={() => exporter.removeEntry(post, index)} disabled={disabled}>
                            <Trash2 size={16} />
                        </IconButton>
                    )}
                </div>
            ))}
            <Button variant="link" size="sm" onClick={() => exporter.addEntry(post)} disabled={disabled}>
                <Plus size={14} />
                משמרת נוספת לעמדה
            </Button>
        </li>
    );
}

interface PreviewStepProps {
    exporter: YalamExport;
    onApply: () => void;
    onClose: () => void;
}

/** What the export would add and change, then the export itself. */
function PreviewStep({ exporter, onApply, onClose }: PreviewStepProps) {
    const { preview } = exporter;
    const busy = exporter.isApplying;

    if (exporter.isLoadingPreview && !busy) return <Spinner label="בודק את הסידור מול Yalam..." />;
    if (exporter.previewError || !preview) {
        return (
            <>
                {exporter.previewError && (
                    <ErrorAlert title="הבדיקה מול Yalam נכשלה" error={exporter.previewError} onRetry={exporter.reloadPreview} />
                )}
                <Footer>
                    <Button variant="outline" onClick={exporter.editLinks}>
                        <Settings2 size={16} />
                        עריכת שיוך עמדות
                    </Button>
                    <Button variant="secondary" onClick={onClose}>סגירה</Button>
                </Footer>
            </>
        );
    }

    const toSend = preview.added.length + preview.updated.length;
    const skipped = preview.skipped.filter(item => !isOtherUnit(item));
    const otherUnit = preview.skipped.filter(isOtherUnit);

    return (
        <div className="space-y-4">
            {exporter.applyError && <ErrorAlert title="הייצוא נכשל" error={exporter.applyError} />}

            <div className="flex flex-wrap gap-2 text-sm">
                <Count label="יתווספו" value={preview.added.length} className="bg-green-50 text-green-700 border-green-200" />
                <Count label="יעודכנו" value={preview.updated.length} className="bg-blue-50 text-blue-700 border-blue-200" />
                <Count label="ללא שינוי" value={preview.unchanged.length} className="bg-slate-50 text-slate-600 border-slate-200" />
            </div>

            <ItemList title="יתווספו ב-Yalam" items={preview.added.map(item => describeItem(item))} />
            <ItemList title="יעודכנו ב-Yalam" items={preview.updated.map(describeUpdate)} />

            {skipped.length > 0 && (
                <InlineAlert
                    variant="warning"
                    title={`${skipped.length} משמרות לא ייוצאו`}
                    items={skipped.map(describeSkip)}
                />
            )}
            {otherUnit.length > 0 && (
                <InlineAlert
                    variant="info"
                    title={`${otherUnit.length} משמרות של עובדים שלא נמצאו ביחידה הזו`}
                    items={otherUnit.map(describeSkip)}
                >
                    אם הם עובדים ביחידה אחרת של האתר, ייצא אותן כשהיחידה שלהם נבחרת. אחרת, בדוק את מזהה ה-Yalam בכרטיס העובד.
                </InlineAlert>
            )}
            {preview.yalam_only.length > 0 && (
                <InlineAlert
                    variant="info"
                    title={`${preview.yalam_only.length} משמרות קיימות רק ב-Yalam`}
                    items={preview.yalam_only.map(item => describeItem(item))}
                >
                    הייצוא לא מוחק אותן. אם הן לא נחוצות, הסר אותן ב-Yalam.
                </InlineAlert>
            )}
            {toSend === 0 && (
                <InlineAlert variant="success" title="אין מה לייצא">הסידור ב-Yalam כבר תואם לסידור השמור.</InlineAlert>
            )}

            <p className="text-xs text-slate-500">
                הייצוא שולח את הסידור השמור לטיוטה ב-Yalam. הוא לא מוחק משמרות ולא מפרסם: את הפרסום עושים ב-Yalam.
            </p>

            <Footer>
                <Button variant="outline" onClick={exporter.editLinks} disabled={busy} className="me-auto">
                    <Settings2 size={16} />
                    עריכת שיוך עמדות
                </Button>
                <Button variant="secondary" onClick={onClose} disabled={busy}>ביטול</Button>
                <Button onClick={onApply} loading={busy} disabled={toSend === 0}>
                    {busy ? 'מייצא ל-Yalam...' : (
                        <>
                            <Send size={16} />
                            ייצוא ל-Yalam
                        </>
                    )}
                </Button>
            </Footer>
        </div>
    );
}

function Count({ label, value, className }: { label: string; value: number; className: string }) {
    return <span className={`px-3 py-1 rounded-full border font-medium ${className}`}>{label}: {value}</span>;
}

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

interface ExportResultViewProps {
    result: YalamExportResult;
    onBack: () => void;
    onClose: () => void;
}

/** An export that ran, but part of it wasn't saved, or was saved with a warning. */
function ExportResultView({ result, onBack, onClose }: ExportResultViewProps) {
    const saved = result.added.length + result.updated.length;
    const absent = result.skipped.filter(item => item.reason === 'absent');

    return (
        <div className="space-y-4">
            {saved > 0 && (
                <InlineAlert variant="success" title={`${saved} משמרות נשמרו ב-Yalam`}>
                    נוספו: {result.added.length} · עודכנו: {result.updated.length}. הסידור ב-Yalam עדיין לא פורסם.
                </InlineAlert>
            )}
            {result.failed.length > 0 && (
                <InlineAlert
                    variant="warning"
                    title={`${result.failed.length} משמרות לא נשמרו ב-Yalam`}
                    items={result.failed.map(item => describeItem(item))}
                >
                    Yalam לא קיבלה אותן. נסה לייצא שוב בעוד מספר דקות: מה שכבר נשמר לא יישלח שוב.
                </InlineAlert>
            )}
            {absent.length > 0 && (
                <InlineAlert
                    variant="warning"
                    title={`${absent.length} משמרות לא נשלחו: העובד נעדר`}
                    items={absent.map(item => describeItem(item))}
                />
            )}
            {result.warnings.length > 0 && (
                <InlineAlert
                    variant="warning"
                    title={`${result.warnings.length} משמרות נשמרו עם אזהרה של Yalam`}
                    items={result.warnings.map(describeWarning)}
                />
            )}
            <Footer>
                <Button variant="outline" onClick={onBack}>חזרה לתצוגה המקדימה</Button>
                <Button variant="secondary" onClick={onClose}>סגירה</Button>
            </Footer>
        </div>
    );
}
