// frontend/src/features/schedule/SchedulePage.tsx
import { useMemo, useState } from 'react';
import { Settings, EyeOff } from 'lucide-react';

import { logError } from '@/api/errors';
import { notify } from '@/lib/notify';
import InlineAlert from '@/components/ui/InlineAlert';
import { PageEmpty, PageSpinner } from '@/components/ui/PageState';
import { UserRole } from '@/types';
import type { ScheduleCopy, ScheduleCopyBoard } from '@/types';
import { useAuth } from '@/context/useAuth';
import { useAppLocation } from '@/context/useAppLocation';
import { useConfirm } from '@/context/confirmContext';
import { useDemo } from '@/features/demo/hooks/useDemo';

import { boardKeyOf, useScheduleWeek } from './hooks/scheduleWeek';
import { useScheduleBoard } from './hooks/useScheduleBoard';
import { useAutoAssign } from './hooks/useAutoAssign';
import { describeFreeze, summarizeFreeze, useScheduleFreeze } from './hooks/useScheduleFreeze';
import { useLocationWeights } from './hooks/useLocationWeights';
import { useWeeklyDemand } from './hooks/useWeeklyDemand';
import { useSchedulePublication } from './hooks/useSchedulePublication';
import { useScheduleCheck } from './hooks/useScheduleCheck';
import { describeSkippedCard, useScheduleCopiesUsage } from './hooks/useScheduleCopies';
import { useConstraintSubmissions } from './hooks/useConstraintSubmissions';
import { useShiftAppearance } from './hooks/useShiftAppearance';
import { useShiftOrder } from './hooks/useShiftOrder';
import { makeNameLookups, makeShortNames } from './hooks/scheduleLabels';
import type { DragPayload, SlotTarget } from './hooks/scheduleEdits';
import ScheduleToolbar from './components/ScheduleToolbar';
import ScheduleCopiesModal from './components/ScheduleCopiesModal';
import ExportToMishmarotModal from './components/ExportToMishmarotModal';
import ExportToYalamModal from './components/ExportToYalamModal';
import EmployeeSidebar from './EmployeeSidebar';
import ScheduleGrid from './ScheduleGrid';
import OptimizationWeightsModal from './OptimizationWeightsModal';
import LocationRulesModal from './LocationRulesModal';
import EmployeeSettingsModal from '@/features/employees/EmployeeSettingsModal';
import EmployeeConstraintsModal from '@/features/constraints/components/EmployeeConstraintsModal';

export default function SchedulePage() {
    const { user } = useAuth();
    // Employees only view the published board
    const isEmployee = user?.role === UserRole.EMPLOYEE;
    const { selectedLocationId, availableLocations } = useAppLocation();
    const locationId = selectedLocationId || null;
    const confirm = useConfirm();
    // The demo has no connection to other systems
    const { isEnabled: isDemo } = useDemo();
    const location = availableLocations.find(loc => loc.id === locationId);
    const hasYalamUnit = !!location?.yalam_comp_id;

    const week = useScheduleWeek();
    const board = useScheduleBoard(locationId, week, isEmployee);
    const demand = useWeeklyDemand(locationId, week.startDate);
    const publication = useSchedulePublication(locationId, week.startDate);
    const weights = useLocationWeights(locationId, !isEmployee);
    const [isRulesOpen, setRulesOpen] = useState(false);
    // The board's shift order, which a scheduler changes from a shift's edit menu
    const shiftOrder = useShiftOrder(locationId, board.shifts);
    const shiftAppearance = useShiftAppearance(locationId);

    const names = makeNameLookups(board.shifts, board.positions, board.employeesMap);
    // Compact name labels for the sidebar and the grid chips (full names stay in tooltips)
    const shortNames = useMemo(() => makeShortNames(board.employees), [board.employees]);
    // The last schedule check; dropped by any edit, week change or location change
    const scheduleCheck = useScheduleCheck(locationId, week.startDate, board.assignments, names);
    // Who hasn't submitted constraints this week (sidebar marker); empty once the week is published
    const pendingConstraintIds = useConstraintSubmissions(locationId, week.startDate, publication.isPublished, !isEmployee);
    // What the next auto-assign leaves as it is
    const freeze = useScheduleFreeze(locationId, week.startDate, board.isLoading || board.loadError ? null : board.assignments);
    const autoAssign = useAutoAssign({
        locationId,
        startDate: week.startDate,
        demandMap: demand.demandMap,
        names,
        freeze: freeze.request,
        onDraft: board.replaceAll,
    });

    const copiesUsage = useScheduleCopiesUsage(locationId, week.startDate, !isEmployee);
    const [isCopiesOpen, setCopiesOpen] = useState(false);
    // The cards the last loaded copy couldn't bring back; belongs to the week, like the board
    const boardKey = boardKeyOf(locationId, week.startDate);
    const [skipped, setSkipped] = useState<{ key: string; copyName: string; items: string[] } | null>(null);
    if (skipped && skipped.key !== boardKey) {
        setSkipped(null);
    }

    const [employeeSearchTerm, setEmployeeSearchTerm] = useState<string>('');
    // The employee whose shift-limits popup is open
    const [settingsEmployeeId, setSettingsEmployeeId] = useState<number | null>(null);
    // The employee whose constraints popup is open
    const [constraintsEmployeeId, setConstraintsEmployeeId] = useState<number | null>(null);
    // The export dialog that is open, by the system it sends to
    const [openExport, setOpenExport] = useState<'Yalam' | 'Mishmarot' | null>(null);

    // Retry for the error state: reload everything the board is built from
    const reloadBoard = () => {
        board.reload();
        demand.reload();
        publication.reload();
    };

    /** Saves the board. The publish flow skips the confirmation and the toast. Returns false when not saved. */
    const handleSaveSchedule = async (silent: boolean = false): Promise<boolean> => {
        if (!silent) {
            const confirmed = await confirm(publication.isPublished
                ? {
                    title: "לשמור את השינויים?",
                    description: "השבוע כבר מפורסם. כל שינוי שיישמר יוצג לעובדים באופן מיידי.",
                    confirmText: "שמירה",
                }
                : {
                    title: "לשמור את השינויים כטיוטה?",
                    description: "הסידור יישמר כטיוטה, והעובדים לא יראו אותו עד שיפורסם.",
                    confirmText: "שמירה",
                });
            if (!confirmed) return false;
        }

        try {
            const result = await board.save();
            if (!silent) {
                notify.success("הסידור נשמר", `נוספו: ${result.added} · עודכנו: ${result.updated} · הוסרו: ${result.removed} · ללא שינוי: ${result.unchanged}`);
            }
            return true;
        } catch (error) {
            notify.error(error, "שמירת הסידור נכשלה");
            return false;
        }
    };

    // Checks the board as it is on screen (unsaved edits included); problems stay above the grid and on the cards
    const handleCheckSchedule = async () => {
        try {
            const result = await scheduleCheck.run();
            if (result && result.violations.length === 0) {
                const notes = result.warnings.length;
                notify.success(
                    "לא נמצאו הפרות",
                    notes > 0
                        ? `הסידור עומד בכל הכללים הקשיחים. נמצאו ${notes} הערות (מפורטות מעל הלוח).`
                        : "הסידור עומד בכל הכללים הקשיחים.",
                );
            }
        } catch (error) {
            notify.error(error, "בדיקת הסידור נכשלה");
        }
    };

    const handlePublish = async () => {
        // Warn about broken hard rules, but never block: the scheduler decides
        let violations = 0;
        try {
            violations = (await scheduleCheck.run())?.violations.length ?? 0;
        } catch (error) {
            logError("Schedule check before publish failed:", error);
        }
        const confirmed = await confirm(violations > 0
            ? {
                title: "לפרסם למרות ההפרות?",
                description: `נמצאו ${violations} הפרות של כללים קשיחים (מפורטות מעל הלוח). העובדים יראו את המשמרות באופן מיידי.`,
                confirmText: "פרסום בכל זאת",
            }
            : {
                title: "לפרסם את הסידור?",
                description: "העובדים יראו את המשמרות באופן מיידי.",
                confirmText: "פרסום",
            });
        if (!confirmed) return;
        // The board on screen is what gets published
        if (await handleSaveSchedule(true)) {
            await publication.setPublished(true);
        }
    };

    const handleUnpublish = async () => {
        const confirmed = await confirm({
            title: "להחזיר את הסידור למצב טיוטה?",
            description: "המשמרות יוסתרו מהעובדים עד לפרסום הבא.",
            confirmText: "החזרה לטיוטה",
        });
        if (!confirmed) return;
        await publication.setPublished(false);
    };

    // The other system gets the saved week, so unsaved edits are saved first
    const handleOpenExport = async (system: 'Yalam' | 'Mishmarot') => {
        if (board.isDirty) {
            const confirmed = await confirm({
                title: "לשמור את השינויים לפני הייצוא?",
                description: publication.isPublished
                    ? `ל-${system} נשלח הסידור השמור, ולכן השינויים שבלוח יישמרו קודם. השבוע כבר מפורסם, והעובדים יראו אותם באופן מיידי.`
                    : `ל-${system} נשלח הסידור השמור, ולכן השינויים שבלוח יישמרו קודם כטיוטה.`,
                confirmText: "שמירה והמשך",
            });
            if (!confirmed || !(await handleSaveSchedule(true))) return;
        }
        setOpenExport(system);
    };

    // A loaded copy is an unsaved draft: only a save makes it the week's schedule
    const handleLoadCopy = (copy: ScheduleCopy, loaded: ScheduleCopyBoard) => {
        board.replaceAll(loaded.assignments, boardKey);
        // It explained the board the copy replaced
        autoAssign.dismissIssues();
        setSkipped(loaded.skipped.length > 0
            ? { key: boardKey, copyName: copy.name, items: loaded.skipped.map(card => describeSkippedCard(card, names, board.employeesMap)) }
            : null);
        setCopiesOpen(false);
        notify.success(`העותק "${copy.name}" נטען ללוח`, 'הסידור השמור לא השתנה. כדי להחליף אותו, יש ללחוץ על "שמירה".');
        // Constraints may have changed since the copy was saved
        scheduleCheck.run(loaded.assignments)
            .catch(error => logError('Schedule check of a loaded copy failed:', error));
    };

    const handleBackToSaved = () => {
        board.discard();
        autoAssign.dismissIssues();
        setSkipped(null);
        setCopiesOpen(false);
    };

    // The slot owns the role: see hooks/scheduleEdits.ts
    const handleDrop = (payload: DragPayload, target: SlotTarget) => {
        if (!board.drop(payload, target)) {
            notify.warning("העובד כבר משובץ במשמרת זו", "אותו עובד לא יכול להופיע פעמיים באותה משמרת.");
        }
    };

    if (!locationId) {
        return (
            <PageEmpty
                icon={<Settings size={48} className="text-slate-300" />}
                title="בחר אתר על מנת לראות סידור"
            />
        );
    }

    if (board.isLoading || demand.isLoading || publication.isLoading) {
        return <PageSpinner />;
    }

    // If any part of the week failed to load, show an error state instead of a board that looks
    // editable: saving it would send incomplete data, and Smart Sync would delete the missing shifts.
    // Week navigation stays available.
    const loadError = board.loadError ?? demand.loadError ?? publication.loadError;
    const canEdit = !isEmployee && !loadError;

    return (
        <div className="flex h-full flex-row gap-4 relative overflow-hidden">
            {canEdit && (
                <EmployeeSidebar
                    employeesMap={board.employeesMap}
                    employeeLabels={shortNames}
                    positions={board.positions}
                    assignments={board.assignments}
                    searchQuery={employeeSearchTerm}
                    onSearchChange={setEmployeeSearchTerm}
                    onEditEmployee={setSettingsEmployeeId}
                    onEditConstraints={setConstraintsEmployeeId}
                    shifts={board.shifts}
                    weekDates={week.dateStrs}
                    pendingConstraintIds={pendingConstraintIds}
                    freeze={freeze}
                />
            )}
            <div className="flex flex-col space-y-3 flex-grow overflow-hidden min-w-0">
                <ScheduleToolbar
                    weekStart={week.weekStart}
                    onPrevWeek={week.goToPrevWeek}
                    onNextWeek={week.goToNextWeek}
                    actions={canEdit ? {
                        isPublished: publication.isPublished,
                        canTuneWeights: !!weights.weights,
                        onTuneWeights: weights.open,
                        onOpenRules: () => setRulesOpen(true),
                        onAutoAssign: autoAssign.run,
                        isGenerating: autoAssign.isGenerating,
                        useLongShifts: autoAssign.useLongShifts,
                        onUseLongShiftsChange: autoAssign.setUseLongShifts,
                        onCheck: handleCheckSchedule,
                        isChecking: scheduleCheck.isChecking,
                        onSave: () => void handleSaveSchedule(),
                        isSaving: board.isSaving,
                        onPublish: handlePublish,
                        onUnpublish: handleUnpublish,
                        isUpdatingPublication: publication.isUpdating,
                        onOpenCopies: () => setCopiesOpen(true),
                        copiesUsage,
                        freeze: freeze.isActive ? {
                            summary: summarizeFreeze(freeze.selection),
                            details: describeFreeze(freeze.selection, names),
                            onClear: freeze.clear,
                        } : undefined,
                        exports: isDemo ? undefined : {
                            onExportToYalam: () => void handleOpenExport('Yalam'),
                            yalamDisabledReason: hasYalamUnit
                                ? null
                                : 'יש לבחור קודם את היחידה של האתר ב-Yalam (בדף האילוצים: ייבוא אילוצים ← סנכרון מ-Yalam)',
                            onExportToMishmarot: () => void handleOpenExport('Mishmarot'),
                        },
                    } : undefined}
                />

                {loadError ? (
                    <InlineAlert
                        variant="error"
                        title="טעינת הסידור נכשלה"
                        action={{ label: 'נסה שוב', onClick: reloadBoard }}
                        className="shrink-0"
                    >
                        {loadError.message}
                    </InlineAlert>
                ) : isEmployee && !publication.isPublished ? (
                    <div className="flex-1 flex flex-col items-center justify-center bg-slate-50 rounded-xl border border-dashed border-slate-300 p-8">
                        <EyeOff size={48} className="text-slate-300 mb-4" />
                        <h3 className="text-xl font-medium text-slate-600">הסידור לשבוע זה טרם פורסם</h3>
                        <p className="text-slate-400 mt-2">תוכל לצפות במשמרות שלך לאחר שהמנהל יפרסם את הסידור.</p>
                    </div>
                ) : (
                    <>
                        {/* What the last auto-assign run needs to explain (red: what the schedule bends, then yellow);
                            stays until dismissed, the next run, or a week change. One dismiss closes them all */}
                        {!isEmployee && autoAssign.issues.map(issue => (
                            <InlineAlert
                                key={issue.variant}
                                variant={issue.variant}
                                title={issue.title}
                                items={issue.items}
                                details={issue.details}
                                onDismiss={autoAssign.dismissIssues}
                                className="shrink-0"
                            >
                                {issue.message}
                            </InlineAlert>
                        ))}
                        {!isEmployee && skipped && (
                            <InlineAlert
                                variant="warning"
                                title={`חלק מהמשמרות בעותק "${skipped.copyName}" לא נטענו`}
                                items={skipped.items}
                                onDismiss={() => setSkipped(null)}
                                className="shrink-0"
                            />
                        )}
                        {/* The last schedule check's problems; cleared by any edit */}
                        {!isEmployee && scheduleCheck.items && scheduleCheck.items.length > 0 && (
                            <InlineAlert
                                variant="error"
                                title={`נמצאו ${scheduleCheck.items.length} הפרות של כללים קשיחים`}
                                items={scheduleCheck.items}
                                onDismiss={scheduleCheck.clear}
                                className="shrink-0"
                            >
                                המשמרות שמפרות כלל מסומנות בלוח באדום.
                            </InlineAlert>
                        )}
                        {/* Not broken rules: weekly minimums the board falls short of */}
                        {!isEmployee && scheduleCheck.warningItems && scheduleCheck.warningItems.length > 0 && (
                            <InlineAlert
                                variant="warning"
                                title={scheduleCheck.warningItems.length === 1
                                    ? 'עובד אחד מתחת למינימום השבועי'
                                    : `${scheduleCheck.warningItems.length} עובדים מתחת למינימום השבועי`}
                                items={scheduleCheck.warningItems}
                                onDismiss={scheduleCheck.dismissWarnings}
                                className="shrink-0"
                            />
                        )}
                        <ScheduleGrid
                            weekDates={week.dates}
                            shiftDefinitions={board.shifts}
                            positions={board.positions}
                            demandMap={demand.demandMap}
                            assignments={board.assignments}
                            employeesMap={board.employeesMap}
                            employeeLabels={shortNames}
                            {...(!isEmployee && {
                                pendingCells: demand.pendingCells,
                                onChangeSlots: demand.changeSlots,
                                issuesByPlacement: scheduleCheck.issuesByPlacement,
                                previousDay: { date: week.previousDay, assignments: board.previousDayAssignments },
                                onDrop: handleDrop,
                                onRemove: board.remove,
                                onUpdateHours: board.setHours,
                                onMoveShift: shiftOrder.move,
                                movingShiftId: shiftOrder.movingId,
                                onUpdateShiftAppearance: shiftAppearance.update,
                                savingAppearanceId: shiftAppearance.savingId,
                                freeze,
                            })}
                        />
                    </>
                )}
            </div>

            {/* Mounted only while open and keyed by employee, so it starts from that employee's settings */}
            {!isEmployee && settingsEmployeeId !== null && board.employeesMap[settingsEmployeeId] && (
                <EmployeeSettingsModal
                    key={settingsEmployeeId}
                    onClose={() => setSettingsEmployeeId(null)}
                    employee={board.employeesMap[settingsEmployeeId]}
                />
            )}

            {/* Constraints popup for one employee, locked to the week on screen */}
            {!isEmployee && constraintsEmployeeId !== null && board.employeesMap[constraintsEmployeeId] && (
                <EmployeeConstraintsModal
                    employee={board.employeesMap[constraintsEmployeeId]}
                    isManager
                    weekStart={week.startDate}
                    onClose={() => setConstraintsEmployeeId(null)}
                    // The last check was run against the old constraints. The save itself refreshes
                    // the sidebar (hover cards, "not submitted" corners).
                    onSaved={scheduleCheck.clear}
                />
            )}

            {canEdit && isCopiesOpen && (
                <ScheduleCopiesModal
                    locationId={locationId}
                    weekStart={week.startDate}
                    assignments={board.assignments}
                    isDirty={board.isDirty}
                    onLoad={handleLoadCopy}
                    onBackToSaved={handleBackToSaved}
                    onClose={() => setCopiesOpen(false)}
                />
            )}

            {canEdit && openExport === 'Yalam' && (
                <ExportToYalamModal
                    locationId={locationId}
                    weekStart={week.startDate}
                    shifts={board.shifts}
                    positions={board.positions}
                    onClose={() => setOpenExport(null)}
                />
            )}

            {canEdit && openExport === 'Mishmarot' && (
                <ExportToMishmarotModal
                    locationId={locationId}
                    weekStart={week.startDate}
                    shifts={board.shifts}
                    positions={board.positions}
                    employees={board.employees}
                    assignments={board.assignments}
                    onClose={() => setOpenExport(null)}
                />
            )}

            {!isEmployee && weights.editing && (
                <OptimizationWeightsModal
                    weights={weights.editing}
                    onChange={weights.setEditing}
                    onSubmit={(e) => { e.preventDefault(); void weights.save(); }}
                    onClose={weights.close}
                    isSubmitting={weights.isSaving}
                    error={weights.saveError}
                />
            )}

            {!isEmployee && isRulesOpen && locationId && (
                <LocationRulesModal
                    locationId={locationId}
                    onClose={() => setRulesOpen(false)}
                    onSaved={scheduleCheck.clear}
                />
            )}
        </div>
    );
}
