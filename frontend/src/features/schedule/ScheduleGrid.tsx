// src/features/schedule/ScheduleGrid.tsx
import { useMemo, useState } from 'react';

import { toCssColor } from '@/lib/color';
import type { Assignment, Employee, Position, ShiftDayDemand, ShiftDefinition } from '@/types';
import { demandKey } from './hooks/useWeeklyDemand';
import type { DragPayload, Placement, SlotTarget } from './hooks/scheduleEdits';
import { findLongShiftCovers } from './hooks/longShiftCover';
import { buildRoleGroups, groupByCell, manualRowsKey } from './hooks/scheduleGridRows';
import { toDateStr } from './hooks/scheduleWeek';
import { dividerClass as shiftDividerClass, THIN_DIVIDER } from './hooks/shiftAppearance';
import { formatDayLabel } from './hooks/scheduleLabels';
import type { ShiftAppearancePatch } from './hooks/useShiftAppearance';
import type { ScheduleFreeze } from './hooks/useScheduleFreeze';
import BoardCell from './components/BoardCell';
import FreezeToggle from './components/FreezeToggle';
import ReadOnlyChip from './components/ReadOnlyChip';
import ShiftEditMenu from './components/ShiftEditMenu';

export interface ScheduleGridProps {
    weekDates: Date[];
    shiftDefinitions: ShiftDefinition[];
    // All roles of the location in display order; archived ones label past assignments
    positions: Position[];
    // Keyed by demandKey(shiftId, date, positionId)
    demandMap: Record<string, ShiftDayDemand>;
    pendingCells?: Set<string>;
    onChangeSlots?: (shiftId: number, dateStr: string, positionId: number, delta: 1 | -1) => void;
    assignments: Assignment[];
    employeesMap: Record<number, Employee>;
    // Compact chip label per employee id; chips show the full name when missing
    employeeLabels?: Map<number, string>;
    // The last schedule check's messages per card, keyed by placementKey(employeeId, shiftId, date)
    issuesByPlacement?: Map<string, string[]>;
    // The Saturday before the week, shown read-only before Sunday (staff only).
    // assignments: as saved in the DB; null when they failed to load
    previousDay?: { date: Date; assignments: Assignment[] | null };

    // Edits; missing for an employee, who only views the board
    onDrop?: (payload: DragPayload, target: SlotTarget) => void;
    onRemove?: (placement: Placement) => void;
    onUpdateHours?: (placement: Placement, startTime: string, endTime: string) => void;
    // Moves a shift one row up (-1) or down (1), from its edit menu; movingShiftId is the one being saved
    onMoveShift?: (shiftId: number, delta: -1 | 1) => void;
    movingShiftId?: number | null;
    // Sets the line under a shift or its background colour, from its edit menu; savingAppearanceId is the one being saved
    onUpdateShiftAppearance?: (shiftId: number, patch: ShiftAppearancePatch) => void;
    savingAppearanceId?: number | null;
    // What the next auto-assign leaves as it is; a lock on each row, day and chip
    freeze?: Pick<ScheduleFreeze, 'isRowFrozen' | 'isDateFrozen' | 'isFrozenByPart' | 'isFrozen' | 'toggleRow' | 'toggleDate' | 'toggleCard'>;
}

export default function ScheduleGrid({
    weekDates,
    shiftDefinitions,
    positions,
    demandMap,
    pendingCells,
    onChangeSlots,
    assignments,
    employeesMap,
    employeeLabels,
    issuesByPlacement,
    previousDay,
    onDrop,
    onRemove,
    onUpdateHours,
    onMoveShift,
    movingShiftId = null,
    onUpdateShiftAppearance,
    savingAppearanceId = null,
    freeze,
}: ScheduleGridProps) {
    const assignmentsByCell = useMemo(() => groupByCell(assignments), [assignments]);

    // The empty slots two long cards cover
    const longShiftCovers = useMemo(
        () => findLongShiftCovers(shiftDefinitions, demandMap, assignments),
        [shiftDefinitions, demandMap, assignments],
    );

    // The read-only previous-day column (undefined: not shown)
    const prevDateStr = previousDay ? toDateStr(previousDay.date) : null;
    const prevAssignments = previousDay?.assignments;
    const prevAssignmentsByCell = useMemo(() => groupByCell(prevAssignments ?? []), [prevAssignments]);

    // UI-only minimum row count per shift and role (keyed by manualRowsKey), set via the shift edit menu
    const [manualRows, setManualRows] = useState<Record<string, number>>({});

    const dateStrs = useMemo(() => weekDates.map(toDateStr), [weekDates]);

    const groupsByShift = useMemo(() => buildRoleGroups({
        shifts: shiftDefinitions,
        positions,
        dateStrs,
        demandMap,
        assignmentsByCell,
        previousDay: prevDateStr ? { dateStr: prevDateStr, assignmentsByCell: prevAssignmentsByCell } : undefined,
        manualRows,
    }), [shiftDefinitions, positions, dateStrs, demandMap, assignmentsByCell, prevDateStr, prevAssignmentsByCell, manualRows]);

    // With a single role on screen the labels leave out the archived-role note, so the board looks as it did before roles
    const showRoles = useMemo(() => {
        const shown = new Set<number>();
        Object.values(groupsByShift).forEach(groups => groups.forEach(g => shown.add(g.position.id)));
        return shown.size > 1;
    }, [groupsByShift]);

    const setRows = (shiftId: number, positionId: number, rows: number) =>
        setManualRows(prev => ({ ...prev, [manualRowsKey(shiftId, positionId)]: rows }));

    return (
        <div className="bg-white rounded-xl shadow-sm border border-slate-200 flex-grow overflow-auto flex flex-col">
            <table className="w-full text-left border-collapse min-w-max">
                <thead>
                    <tr>
                        {/* Header cells are sticky; shadows replace borders, which scroll away under border-collapse.
                            The inset shadow is the thick line under the header (slate-400, like the line between shifts) */}
                        <th className="p-3 border-b border-r bg-slate-50 font-semibold text-slate-700 w-36 sticky top-0 left-0 z-30 shadow-[1px_0_0_0_#e5e7eb,inset_0_-6px_0_0_#94a3b8] text-right">
                           משמרת
                        </th>
                        {/* Read-only: last Saturday as saved, so the week's start can be planned around it */}
                        {previousDay && (
                            <th className="p-3 border-b border-r border-l-2 border-l-slate-300 bg-slate-100 text-center w-24 sticky top-0 z-20 shadow-[inset_0_-6px_0_0_#94a3b8]">
                                <div className="font-semibold text-slate-400">
                                    {previousDay.date.toLocaleDateString('he-IL', { weekday: 'short' })}
                                </div>
                                <div className="text-xs text-slate-300">
                                    {previousDay.date.toLocaleDateString('he-IL', { month: 'numeric', day: 'numeric' })}
                                </div>
                                {previousDay.assignments === null && (
                                    <div className="text-[10px] text-red-500">לא נטען</div>
                                )}
                            </th>
                        )}
                        {weekDates.map((date, idx) => (
                            <th key={idx} className="p-3 border-b border-r bg-slate-50 text-center w-32 sticky top-0 z-20 shadow-[inset_0_-6px_0_0_#94a3b8]">
                                <div className="font-semibold text-slate-700">
                                    {date.toLocaleDateString('he-IL', { weekday: 'short' })}
                                </div>
                                <div className="text-xs text-slate-500">
                                    {date.toLocaleDateString('he-IL', { month: 'numeric', day: 'numeric' })}
                                </div>
                                {freeze && (
                                    <FreezeToggle
                                        target={formatDayLabel(dateStrs[idx])}
                                        isFrozen={freeze.isDateFrozen(dateStrs[idx])}
                                        onToggle={() => freeze.toggleDate(dateStrs[idx])}
                                        className="absolute left-1 top-1"
                                    />
                                )}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {shiftDefinitions.map((shift, shiftIndex) => {
                        const groups = groupsByShift[shift.id] ?? [];
                        const prevShift = shiftDefinitions[shiftIndex - 1];
                        const isLastShift = shiftIndex === shiftDefinitions.length - 1;
                        // The line above the shift is the one the shift above chose to have under it
                        const shiftDivider = prevShift ? shiftDividerClass(prevShift, shift) : '';
                        // The shift's background colour fills its label and day cells (not the read-only previous day)
                        const background = shift.color ? toCssColor(shift.color) : undefined;

                        return groups.map((group, groupIndex) => Array.from({ length: group.rows }).map((_, slotIndex) => {
                            const position = group.position;
                            // Rows can be added to active roles only; archived roles label past assignments
                            const canEditRows = !!onChangeSlots && position.is_active;
                            const isFirstShiftRow = groupIndex === 0 && slotIndex === 0;
                            // The shift's line on its first row, thin between the roles of a shift
                            const dividerClass = isFirstShiftRow
                                ? shiftDivider
                                : (slotIndex === 0 ? THIN_DIVIDER : "");

                            return (
                                <tr key={`${shift.id}-${position.id}-slot-${slotIndex}`} className="hover:bg-slate-50/50 transition">
                                {/* One label per role group: shift, role and hours, so each group reads as its own shift */}
                                {slotIndex === 0 && (
                                    <td
                                        rowSpan={group.rows}
                                        className={`p-3 border-b border-r bg-white sticky left-0 z-10 shadow-[1px_0_0_0_#e5e7eb] align-top text-right ${dividerClass}`}
                                        style={background ? { backgroundColor: background } : undefined}
                                    >
                                        <div className="flex items-center gap-1">
                                            {/* The row items edit this group's rows only; the move and look items change the whole shift */}
                                            {(onMoveShift || onUpdateShiftAppearance || canEditRows) && (
                                                <ShiftEditMenu
                                                    {...(canEditRows && {
                                                        canRemove: group.rows > group.baseRows,
                                                        onAddRow: () => setRows(shift.id, position.id, group.rows + 1),
                                                        onRemoveRow: () => setRows(shift.id, position.id, group.rows - 1),
                                                    })}
                                                    {...(onMoveShift && {
                                                        onMoveUp: shiftIndex > 0 ? () => onMoveShift(shift.id, -1) : undefined,
                                                        onMoveDown: !isLastShift ? () => onMoveShift(shift.id, 1) : undefined,
                                                        moving: movingShiftId !== null,
                                                    })}
                                                    {...(onUpdateShiftAppearance && {
                                                        // The last shift has nothing under it
                                                        ...(!isLastShift && {
                                                            divider: shift.divider_below,
                                                            onDividerChange: divider => onUpdateShiftAppearance(shift.id, { divider_below: divider }),
                                                        }),
                                                        color: shift.color,
                                                        onColorChange: color => onUpdateShiftAppearance(shift.id, { color }),
                                                        saving: savingAppearanceId !== null,
                                                    })}
                                                />
                                            )}
                                            {freeze && (
                                                <FreezeToggle
                                                    target={`${shift.name} · ${position.name}`}
                                                    isFrozen={freeze.isRowFrozen(shift.id, position.id)}
                                                    onToggle={() => freeze.toggleRow(shift.id, position.id)}
                                                />
                                            )}
                                            <div className="font-medium text-slate-800">{shift.name}</div>
                                        </div>
                                        {showRoles && !position.is_active && <div className="text-[10px] text-slate-500 mt-0.5">(בארכיון)</div>}
                                        <div className="text-xs text-slate-500" dir="ltr" style={{ display: 'inline-block' }}>{shift.start_time} - {shift.end_time}</div>
                                    </td>
                                )}
                                {/* Previous-day cell: no drop handlers, so nothing can be dropped here */}
                                {prevDateStr && (() => {
                                    const prevAssignment = (prevAssignmentsByCell[demandKey(shift.id, prevDateStr, position.id)] || [])[slotIndex];
                                    return (
                                        <td className={`p-1 border-b border-r border-l-2 border-l-slate-300 align-middle bg-slate-50 ${dividerClass}`}>
                                            {prevAssignment ? (
                                                <ReadOnlyChip
                                                    assignment={prevAssignment}
                                                    employee={employeesMap[prevAssignment.employee_id]}
                                                    label={employeeLabels?.get(prevAssignment.employee_id)}
                                                    shift={shift}
                                                />
                                            ) : (
                                                <div className="h-10 w-full" />
                                            )}
                                        </td>
                                    );
                                })()}
                                {dateStrs.map((dateStr) => {
                                    const cellKey = demandKey(shift.id, dateStr, position.id);
                                    // Archived roles have no demand, and theirs can't be edited
                                    const required = position.is_active ? (demandMap[cellKey]?.required_employees ?? 0) : 0;
                                    const cellAssignments = assignmentsByCell[cellKey] ?? [];
                                    const canChangeSlots = !!onChangeSlots && position.is_active && cellKey in demandMap;
                                    const freezeCell = {
                                        shiftId: shift.id,
                                        positionId: position.id,
                                        date: dateStr,
                                        employeeId: cellAssignments[slotIndex]?.employee_id,
                                    };

                                    return (
                                        <BoardCell
                                            key={dateStr}
                                            shift={shift}
                                            position={position}
                                            dateStr={dateStr}
                                            slotIndex={slotIndex}
                                            dividerClass={dividerClass}
                                            background={background}
                                            cellAssignments={cellAssignments}
                                            required={required}
                                            cover={longShiftCovers[cellKey]?.[slotIndex - cellAssignments.length]}
                                            employeesMap={employeesMap}
                                            employeeLabels={employeeLabels}
                                            issuesByPlacement={issuesByPlacement}
                                            onChangeSlots={canChangeSlots ? (delta) => onChangeSlots(shift.id, dateStr, position.id, delta) : undefined}
                                            isPending={!!pendingCells?.has(cellKey)}
                                            isFrozen={freeze?.isFrozen(freezeCell)}
                                            onToggleFreeze={freeze && !freeze.isFrozenByPart(freezeCell) ? freeze.toggleCard : undefined}
                                            onDrop={onDrop}
                                            onRemove={onRemove}
                                            onUpdateHours={onUpdateHours}
                                        />
                                    );
                                })}
                            </tr>
                        )}));
                    })}
                </tbody>
            </table>
        </div>
    );
}
