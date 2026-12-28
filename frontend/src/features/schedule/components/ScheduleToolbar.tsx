// src/features/schedule/components/ScheduleToolbar.tsx
import { Settings, Play, Save, ChevronLeft, ChevronRight, Send, EyeOff, ShieldCheck, Lock, Copy, ListChecks } from 'lucide-react';

import Button from '@/components/ui/Button';
import IconButton from '@/components/ui/IconButton';
import ExportMenu, { type ExportMenuProps } from './ExportMenu';

interface ScheduleActions {
    isPublished: boolean;
    // The weights loaded, so the tuning modal can open
    canTuneWeights: boolean;
    onTuneWeights: () => void;
    // The location's hard rules (the site settings' "כללי שיבוץ"), in a modal
    onOpenRules: () => void;
    onAutoAssign: () => void;
    isGenerating: boolean;
    // Whether auto-assign may cover slots that would stay empty with long shifts
    useLongShifts: boolean;
    onUseLongShiftsChange: (on: boolean) => void;
    onCheck: () => void;
    isChecking: boolean;
    onSave: () => void;
    isSaving: boolean;
    onPublish: () => void;
    onUnpublish: () => void;
    isUpdatingPublication: boolean;
    onOpenCopies: () => void;
    // "used/limit" of the week's saved copies; null until they load
    copiesUsage: string | null;
    // What the next auto-assign leaves as it is; missing when nothing is frozen
    freeze?: {
        summary: string;
        // The frozen parts by name, as the tooltip: an employee may be hidden by the sidebar's filter
        details: string[];
        onClear: () => void;
    };
    // The exports to Yalam and Mishmarot; missing where they aren't offered (the demo)
    exports?: Omit<ExportMenuProps, 'disabled'>;
}

interface ScheduleToolbarProps {
    weekStart: Date;
    onPrevWeek: () => void;
    onNextWeek: () => void;
    // Staff on a week that loaded; missing for employees and while the week failed to load
    actions?: ScheduleActions;
}

/** Week navigation, and for staff the week's status and actions. */
export default function ScheduleToolbar({ weekStart, onPrevWeek, onNextWeek, actions }: ScheduleToolbarProps) {
    return (
        <div className="bg-white p-2 rounded-xl shadow-sm border border-slate-200 flex justify-between items-center shrink-0">
            <div className="flex items-center flex-wrap">
                <div className="flex items-center gap-3 bg-white border border-slate-200 rounded-lg p-1 shadow-sm">
                    <IconButton label="שבוע הקודם" onClick={onPrevWeek}>
                        <ChevronRight size={20} />
                    </IconButton>

                    <span className="font-medium text-sm text-slate-800 min-w-[140px] text-center">
                        שבוע - {weekStart.toLocaleDateString('he-IL')}
                    </span>

                    <IconButton label="שבוע הבא" onClick={onNextWeek}>
                        <ChevronLeft size={20} />
                    </IconButton>
                </div>

                {actions && (
                    <div className={`mr-4 px-3 py-1 rounded-full text-sm font-semibold border ${actions.isPublished ? 'bg-green-100 text-green-700 border-green-200' : 'bg-amber-100 text-amber-700 border-amber-200'}`}>
                        {actions.isPublished ? 'פורסם' : 'טיוטה'}
                    </div>
                )}

                {actions && (
                    <Button
                        onClick={actions.onOpenCopies}
                        // An auto-assign result would land on top of a copy loaded meanwhile
                        disabled={actions.isSaving || actions.isGenerating}
                        title="שמירת עותק של הלוח, וטעינת עותק שנשמר"
                        variant="outline"
                        size="sm"
                        className="mr-2"
                    >
                        <Copy size={16} />
                        {actions.copiesUsage ? `עותקים (${actions.copiesUsage})` : 'עותקים'}
                    </Button>
                )}

                {actions?.freeze && (
                    <div className="mr-2 flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-sm text-blue-700">
                        <span className="flex items-center gap-1" title={['השיבוץ האוטומטי לא ישנה את:', ...actions.freeze.details].join('\n')}>
                            <Lock size={14} aria-hidden="true" />
                            מוקפא: {actions.freeze.summary}
                        </span>
                        <Button variant="link" onClick={actions.freeze.onClear} className="underline">ביטול הקפאה</Button>
                    </div>
                )}
            </div>

            {actions && <ActionButtons {...actions} />}
        </div>
    );
}

function ActionButtons({
    isPublished,
    canTuneWeights,
    onTuneWeights,
    onOpenRules,
    onAutoAssign,
    isGenerating,
    useLongShifts,
    onUseLongShiftsChange,
    onCheck,
    isChecking,
    onSave,
    isSaving,
    onPublish,
    onUnpublish,
    isUpdatingPublication,
    exports,
}: ScheduleActions) {
    return (
        <div className="flex space-x-3 space-x-reverse">

            <Button
                onClick={onTuneWeights}
                disabled={!canTuneWeights}
                title={canTuneWeights ? undefined : 'משקלים לא נטענו'}
                className="bg-slate-500 text-white hover:bg-slate-600 focus-visible:ring-slate-400"
            >
                <Settings size={18} />
                כיוונון השיבוץ
            </Button>

            <Button
                onClick={onOpenRules}
                title="כללים קשיחים של האתר, כמו בהגדרות האתר"
                className="bg-slate-500 text-white hover:bg-slate-600 focus-visible:ring-slate-400"
            >
                <ListChecks size={18} />
                כללי שיבוץ
            </Button>

            <Button
                onClick={onAutoAssign}
                loading={isGenerating}
                className="bg-blue-500 hover:bg-blue-600 focus-visible:ring-blue-400"
            >
                {!isGenerating && <Play size={18} />}
                {isGenerating ? 'מריץ מנוע...' : 'שיבוץ אוטומטי'}
            </Button>

            <label
                title={'לשיבוץ האוטומטי: עמדה שתישאר ריקה תכוסה בשתי משמרות של 12 שעות, לפניה ואחריה.\nרק עובדים שסימנו "משמרת ארוכה" באילוצים, ורק כשאין מספיק עובדים.'}
                className={`flex max-w-[7.5rem] items-center gap-2 text-xs leading-tight text-slate-700 ${isGenerating ? 'opacity-50' : 'cursor-pointer'}`}
            >
                <input
                    type="checkbox"
                    checked={useLongShifts}
                    disabled={isGenerating}
                    onChange={e => onUseLongShiftsChange(e.target.checked)}
                    className="h-4 w-4 shrink-0 accent-violet-600"
                />
                השלמה במשמרות ארוכות
            </label>

            {/* Check the board against the engine's rules */}
            <Button
                onClick={onCheck}
                loading={isChecking}
                disabled={isSaving || isGenerating}
                className="bg-orange-400 text-white hover:bg-orange-500 focus-visible:ring-orange-300"
            >
                {!isChecking && <ShieldCheck size={18} />}
                {isChecking ? 'בודק...' : 'בדיקת סידור'}
            </Button>

            <Button
                onClick={onSave}
                loading={isSaving}
                disabled={isGenerating}
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
            >
                {!isSaving && <Save size={18} />}
                {isSaving ? 'שומר...' : 'שמירה'}
            </Button>

            {isPublished ? (
                <Button
                    onClick={onUnpublish}
                    loading={isUpdatingPublication}
                    className="bg-amber-50 text-amber-700 border border-amber-200 hover:bg-amber-100"
                >
                    {!isUpdatingPublication && <EyeOff size={18} />}
                    ביטול פרסום
                </Button>
            ) : (
                <Button
                    variant="success"
                    onClick={onPublish}
                    loading={isUpdatingPublication}
                    disabled={isSaving || isGenerating || isChecking}
                >
                    {!isUpdatingPublication && <Send size={18} />}
                    פרסום
                </Button>
            )}

            {/* After the week is final: into another system */}
            {exports && <ExportMenu {...exports} disabled={isSaving || isGenerating} />}
        </div>
    );
}
