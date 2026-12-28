// src/features/constraints/WeeklyConstraintsBoard.tsx
import { useId, useState } from 'react';
import { useWeeklyConstraints } from './hooks/useWeeklyConstraints';
import { useDefaultConstraints } from './hooks/useDefaultConstraints';
import { Save, XCircle, CalendarDays } from 'lucide-react';
import { useShiftDefinitions } from './hooks/useShiftDefinitions';
import { useAppLocation } from '@/context/useAppLocation';
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import { Input, Textarea } from '@/components/ui/Input';
import Label from '@/components/ui/Label';
import ConstraintsGrid, { type GridColumn } from './components/ConstraintsGrid';

export interface WeeklyConstraintsBoardProps {
    employeeId: number;
    employeeName: string;
    isManager: boolean;
    onCancel?: () => void;
    // Called after the week is saved (not after the default week is saved)
    onSaveSuccess?: () => void;
    // Called after the default week is saved
    onDefaultsSaveSuccess?: () => void;
    // Locks the board to this week (a Sunday, YYYY-MM-DD) and hides the week picker
    weekStart?: string;
}

type BoardMode = 'week' | 'defaults';
// What a tap on a cell sets: its constraint, or the "can work a long shift" mark beside it
type TapMode = 'constraint' | 'long';

// 0 = Sunday ... 6 = Saturday, like the API's day_of_week
const DAY_NAMES = ['ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת'];
const DEFAULT_COLUMNS: GridColumn[] = DAY_NAMES.map((name, day) => ({ key: String(day), title: name }));

const MODES: { mode: BoardMode; label: string }[] = [
    { mode: 'week', label: 'אילוצים לשבוע' },
    { mode: 'defaults', label: 'אילוצים קבועים' },
];

const TAP_MODES: { tapMode: TapMode; label: string; activeClasses: string }[] = [
    { tapMode: 'constraint', label: 'אילוצים', activeClasses: 'bg-blue-600 text-white border-blue-600' },
    { tapMode: 'long', label: 'משמרת ארוכה', activeClasses: 'bg-violet-600 text-white border-violet-600' },
];

const tapHelp = (tapMode: TapMode, isManager: boolean): string => {
    if (tapMode === 'long') return 'לחץ על תא כדי לסמן או לבטל: יכול משמרת ארוכה (12 שעות). הסימון לא משנה את האילוץ בתא';
    return isManager
        ? 'לחץ על תא: פנוי ➔ לא יכול ➔ מעדיף ➔ חייב'
        : 'לחץ על תא כדי לשנות: פנוי ➔ לא יכול ➔ מעדיף';
};

export default function WeeklyConstraintsBoard({
    employeeId,
    employeeName,
    isManager,
    onCancel,
    onSaveSuccess,
    onDefaultsSaveSuccess,
    weekStart
}: WeeklyConstraintsBoardProps) {

    // Get the selected location ID from the global context
    const { selectedLocationId } = useAppLocation();

    // Check if a valid location is selected (must be a number)
    const hasValidLocation = typeof selectedLocationId === 'number';

    // The board rows (groups of shifts); nothing is fetched until a location is selected
    const { rows, isLoadingShifts, shiftsError } = useShiftDefinitions(
        hasValidLocation ? selectedLocationId : null
    );

    const [mode, setMode] = useState<BoardMode>('week');
    // Always opens on the constraints, so nobody marks long shifts by mistake
    const [tapMode, setTapMode] = useState<TapMode>('constraint');
    const longMode = tapMode === 'long';
    // Ids that link the week and note labels to their fields, unique per board
    const weekStartId = useId();
    const noteId = useId();

    // Both boards stay loaded, so switching between them keeps unsaved edits
    const weekly = useWeeklyConstraints({ employeeId, isManager, initialStartDate: weekStart });
    const defaults = useDefaultConstraints({ employeeId, isManager });

    const isWeek = mode === 'week';
    const isLoading = isWeek ? weekly.isLoading : defaults.isLoading;
    const loadError = isWeek ? weekly.loadError : defaults.loadError;
    const isSubmitting = isWeek ? weekly.isSubmitting : defaults.isSubmitting;
    const isOverlayLoading = isLoading || isLoadingShifts;

    const weekColumns: GridColumn[] = weekly.weekDays.map((date) => ({
        key: date,
        title: new Date(date).toLocaleDateString('he-IL', { weekday: 'short' }),
        subtitle: date.split('-').reverse().join('/'),
    }));

    const handleSave = async () => {
        if (isWeek) {
            // The hook reports success or failure to the user; this only tells the parent
            if (await weekly.saveConstraints()) onSaveSuccess?.();
            return;
        }
        // The save also reloads the weeks, so one that still shows the defaults shows the new ones
        // (unsaved edits of the week stay on screen)
        if (await defaults.saveDefaults()) onDefaultsSaveSuccess?.();
    };

    return (
        <div className="flex flex-col w-full bg-white rounded-xl" dir="rtl">
            {/* Header Section */}
            <div className="flex flex-wrap justify-between items-center gap-3 mb-4">
                <div>
                    <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2">
                        <CalendarDays className="text-blue-600" />
                       אילוצים עבור:  {employeeName}
                    </h2>
                    <p className="text-sm text-slate-500 mt-1">
                        {tapHelp(tapMode, isManager)}
                    </p>
                </div>

                <div className="flex flex-wrap items-end gap-3">
                    {/* Board mode: one week, or the default week every unsaved week starts with */}
                    <div role="tablist" className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1">
                        {MODES.map(({ mode: option, label }) => (
                            <button
                                key={option}
                                role="tab"
                                aria-selected={mode === option}
                                onClick={() => setMode(option)}
                                disabled={isSubmitting}
                                className={`px-3 py-1.5 text-sm rounded-md transition font-medium ${
                                    mode === option ? 'bg-white text-blue-700 shadow-sm' : 'text-slate-600 hover:text-slate-800'
                                }`}
                            >
                                {label}
                            </button>
                        ))}
                    </div>

                    {/* Week Selection (hidden when the parent locks the week) */}
                    {isWeek && !weekStart && (
                        <FormField label="תאריך תחילת שבוע" htmlFor={weekStartId} className="bg-slate-50 p-2 rounded-lg border border-slate-200">
                            <Input
                                id={weekStartId}
                                type="date"
                                value={weekly.syncStartDate}
                                // Clearing the field gives '', which isn't a week; keep the current one
                                onChange={(e) => { if (e.target.value) weekly.setSyncStartDate(e.target.value); }}
                                className="w-auto p-1.5"
                            />
                        </FormField>
                    )}
                </div>
            </div>

            {/* Error banner for shift definitions */}
            {shiftsError && <InlineAlert variant="error" className="mb-4">{shiftsError}</InlineAlert>}

            {isWeek && weekly.usesDefaults && !weekly.loadError && (
                <InlineAlert variant="info" className="mb-4">
                    השבוע מולא מהאילוצים הקבועים ועדיין לא נשמר. שמירה תקבע אותו לשבוע הזה.
                </InlineAlert>
            )}
            {!isWeek && (
                <InlineAlert variant="info" className="mb-4">
                    האילוצים הקבועים ממלאים כל שבוע שעוד לא נשמר. שבוע שנשמר או פורסם לא משתנה.
                </InlineAlert>
            )}

            {/* What a tap marks */}
            {!loadError && (
                <div role="group" aria-label="מה מסמנים בלחיצה על תא" className="flex flex-wrap items-center gap-2 mb-3">
                    <span className="text-sm text-slate-600">סימון:</span>
                    {TAP_MODES.map(({ tapMode: option, label, activeClasses }) => (
                        <button
                            key={option}
                            type="button"
                            aria-pressed={tapMode === option}
                            onClick={() => setTapMode(option)}
                            className={`px-3 py-1.5 text-sm rounded-full border transition font-medium ${
                                tapMode === option ? activeClasses : 'bg-white text-slate-600 border-slate-300 hover:bg-slate-50'
                            }`}
                        >
                            {label}
                        </button>
                    ))}
                </div>
            )}

            {/* If the board didn't load, show why instead of an empty grid that could be saved over it */}
            {loadError ? (
                <InlineAlert
                    variant="error"
                    title={isWeek ? 'טעינת האילוצים נכשלה' : 'טעינת האילוצים הקבועים נכשלה'}
                    action={{ label: 'נסה שוב', onClick: isWeek ? weekly.reload : defaults.reload }}
                    className="mb-4"
                >
                    {loadError.message}
                </InlineAlert>
            ) : isWeek ? (
                <ConstraintsGrid
                    columns={weekColumns}
                    rows={rows}
                    isLoading={weekly.isLoading}
                    isLoadingShifts={isLoadingShifts}
                    getType={(date, groupId) =>
                        weekly.constraintsList.find(c => c.date === date && c.group_id === groupId)?.constraint_type}
                    isLong={(date, groupId) => weekly.longShifts.some(m => m.date === date && m.group_id === groupId)}
                    longMode={longMode}
                    onToggle={longMode ? weekly.toggleLongShift : weekly.toggleConstraint}
                />
            ) : (
                <ConstraintsGrid
                    columns={DEFAULT_COLUMNS}
                    rows={rows}
                    isLoading={defaults.isLoading}
                    isLoadingShifts={isLoadingShifts}
                    getType={(day, groupId) =>
                        defaults.defaults.find(c => c.day_of_week === Number(day) && c.group_id === groupId)?.constraint_type}
                    isLong={(day, groupId) =>
                        defaults.longShifts.some(m => m.day_of_week === Number(day) && m.group_id === groupId)}
                    longMode={longMode}
                    onToggle={(day, groupId) =>
                        (longMode ? defaults.toggleDefaultLongShift : defaults.toggleDefault)(Number(day), groupId)}
                />
            )}

            {/* Weekly Note Textarea Section (a note belongs to one week) */}
            {isWeek && (
                <div className="mb-2">
                    <Label htmlFor={noteId} className="mb-2 text-sm">
                        הערות לשבוע זה:
                    </Label>
                    <Textarea
                        id={noteId}
                        rows={2}
                        value={weekly.note || ''}
                        onChange={(e) => weekly.setNote(e.target.value)}
                        disabled={isOverlayLoading || isSubmitting || !!weekly.loadError}
                        className="min-h-[56px] resize-y rounded-lg p-3"
                    />
                </div>
            )}

            {/* Bottom Actions Section - sticks to the bottom of the nearest scroller (page main / modal body).
                The white shadow hides rows in that scroller's 16px padding, below the bar */}
            <div className="sticky bottom-0 z-20 bg-white flex justify-end gap-3 pt-3 pb-1 border-t border-slate-200 shadow-[0_16px_0_0_white]">
                {onCancel && (
                    <Button variant="secondary" onClick={onCancel} disabled={isSubmitting} className="px-5">
                        <XCircle size={18} />
                        ביטול
                    </Button>
                )}
                <Button
                    variant="success"
                    onClick={handleSave}
                    loading={isSubmitting}
                    // Also disabled while loading, when the board failed to load, with no rows, or without a valid location
                    disabled={isOverlayLoading || !!loadError || !!shiftsError || rows.length === 0 || !hasValidLocation}
                    className="px-5"
                >
                    {/* While saving, the button's spinner takes the icon's place */}
                    {!isSubmitting && <Save size={18} />}
                    {isSubmitting ? 'שומר...' : isWeek ? 'שמור אילוצים' : 'שמור אילוצים קבועים'}
                </Button>
            </div>
        </div>
    );
}
