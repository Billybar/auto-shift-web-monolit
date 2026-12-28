import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, Check, Edit } from 'lucide-react';
import { HoverCard } from 'radix-ui';
import { employeeConstraintsQuery } from '@/api/queries';
import IconButton from '@/components/ui/IconButton';
import { toCssColor } from '@/lib/color';
import type { Assignment, Employee, LongShiftMark, Position, ShiftDefinition, WeeklyConstraint } from '@/types';
import { cellMark } from '@/features/constraints/hooks/cellMarks';
import PositionBadge from '@/features/positions/PositionBadge';
import { positionRank } from '@/features/positions/positionRank';
import type { DragPayload } from './hooks/scheduleEdits';
import FreezeToggle from './components/FreezeToggle';

interface EmployeeSidebarRowProps {
    emp: Employee;
    // Compact name shown on the chip; falls back to the full name
    label?: string;
    // Active roles of the location, in display order
    positions: Position[];
    // Role badges are shown only when the site has more than one role
    showPositions: boolean;
    assignments: Assignment[];
    onEdit: (employeeId: number) => void;
    // Opens the employee's constraints for the week (a click on the shift-count box)
    onEditConstraints: (employeeId: number) => void;
    weekDates: string[];
    shifts: ShiftDefinition[];
    // The employee hasn't submitted constraints for the week: it shows their defaults (empty or not)
    hasPendingConstraints: boolean;
    // The next auto-assign leaves the employee's week as it is
    isFrozen?: boolean;
    onToggleFreeze?: (employeeId: number) => void;
}

const NO_CONSTRAINTS: WeeklyConstraint[] = [];
const NO_LONG_SHIFTS: LongShiftMark[] = [];

const PENDING_CONSTRAINTS_LABEL ='לא הוגשו אילוצים לשבוע זה';
const EDIT_CONSTRAINTS_LABEL = 'לחיצה לעריכת אילוצים';

export default function SidebarEmployeeRow({
    emp,
    label,
    positions,
    showPositions,
    assignments,
    onEdit,
    onEditConstraints,
    weekDates,
    shifts,
    hasPendingConstraints,
    isFrozen = false,
    onToggleFreeze
}: EmployeeSidebarRowProps) {
    const [isHovered, setIsHovered] = useState(false);

    // The week's constraints, fetched on hover and cached per week. A constraints save refreshes them.
    const { data } = useQuery({
        ...employeeConstraintsQuery(emp.id, weekDates[0], weekDates[weekDates.length - 1]),
        enabled: isHovered && weekDates.length > 0,
        // Hovering again within a minute shows the cached copy without asking the server
        staleTime: 60_000,
    });
    const constraints = data?.constraints ?? NO_CONSTRAINTS;
    // Where the employee agreed to a 12-hour shift: one mark per constraints-board row and date
    const longShifts = data?.long_shifts ?? NO_LONG_SHIFTS;
    const note = data?.note || null;

    // Calculate how many shifts this employee has directly from the current un-saved state
    const shiftCount = assignments.filter(a => a.employee_id === emp.id).length;

    // The employee's active roles; without one, auto-assign leaves them out
    const heldPositions = positions.filter(p => emp.position_ids.includes(p.id));

    const fullName = emp.user ? `${emp.user.first_name || ''} ${emp.user.last_name || ''}`.trim() : 'Unknown';

    return (
        <div className="w-full">
        <div className="flex items-center gap-1 w-full relative">
            
            {/* 1. The Draggable Area */}
            <div 
                draggable 
                onDragStart={(e) => {
                    const payload: DragPayload = { type: 'FROM_SIDEBAR', employee_id: emp.id };
                    e.dataTransfer.setData('application/json', JSON.stringify(payload));
                }}
                className="group relative h-8 flex-1 min-w-0 rounded border border-slate-200 flex items-center justify-center shadow-sm cursor-grab active:cursor-grabbing hover:opacity-80 transition"
                style={{ 
                    backgroundColor: toCssColor(emp.color),
                    color: '#1e293b' 
                }}
                title={`${fullName}\nלחץ וגרור לטבלה כדי לשבץ`}
            >
                {/* The row has no room for another button, so the lock sits on the chip: on hover or focus, and always when frozen */}
                {onToggleFreeze && (
                    <FreezeToggle
                        target={fullName}
                        isFrozen={isFrozen}
                        onToggle={() => onToggleFreeze(emp.id)}
                        className={`absolute inset-y-0 right-0.5 z-10 my-auto h-6 bg-white ${isFrozen ? '' : 'opacity-0 group-hover:opacity-100 focus-visible:opacity-100'}`}
                    />
                )}
                <span className={`text-xs font-semibold truncate px-2 drop-shadow-sm block w-full text-center ${isFrozen ? 'pr-7' : ''}`}>
                    {label || fullName}
                </span>
                {heldPositions.length === 0 && (
                    <span title="לעובד אין תפקיד פעיל, ולכן השיבוץ האוטומטי לא ישבץ אותו" className="me-1 shrink-0">
                        <AlertTriangle size={13} className="text-amber-600" />
                    </span>
                )}
            </div>

            {/* 2. Shift Count & Hover Grid: hover previews the week, a click opens the constraints editor.
                The card is controlled so the click can close it: it is portaled above the page and
                would otherwise stay over the editor until the mouse moves. */}
            <HoverCard.Root open={isHovered} openDelay={150} closeDelay={150} onOpenChange={setIsHovered}>
            <HoverCard.Trigger asChild>
            <button
                type="button"
                onClick={() => {
                    setIsHovered(false);
                    onEditConstraints(emp.id);
                }}
                className="relative h-8 w-8 flex items-center justify-center rounded border border-slate-200 bg-slate-50 shadow-sm shrink-0 cursor-pointer hover:bg-slate-100 transition"
                title={EDIT_CONSTRAINTS_LABEL}
                aria-label={`${EDIT_CONSTRAINTS_LABEL}: ${fullName}`}
            >
                <span className="text-sm font-bold text-slate-700">{shiftCount}</span>
                {/* Sky corner: no constraints submitted this week (amber corners mean a role mismatch on the grid) */}
                {hasPendingConstraints && (
                    <span
                        className="absolute top-0 left-0 w-0 h-0 rounded-tl border-t-[10px] border-t-sky-500 border-r-[10px] border-r-transparent"
                        role="img"
                        title={PENDING_CONSTRAINTS_LABEL}
                        aria-label={PENDING_CONSTRAINTS_LABEL}
                    />
                )}
            </button>
            </HoverCard.Trigger>

                {/* The Weekly Popup Grid. Radix keeps it inside the viewport (flips / shifts near the edges);
                    a site with many shifts is taller than the screen, so the card is capped at the free
                    height and the table scrolls (the close delay gives the mouse time to cross into it) */}
                {weekDates && weekDates.length > 0 && (
                    <HoverCard.Portal>
                    <HoverCard.Content
                        side="left"
                        align="start"
                        sideOffset={10}
                        collisionPadding={8}
                        className="bg-white border border-slate-300 shadow-2xl rounded-lg p-2 z-50 w-max min-w-[240px] cursor-default flex flex-col max-h-[var(--radix-hover-card-content-available-height)]"
                        dir="rtl"
                    >
                        <div className="shrink-0 text-xs font-bold text-slate-700 mb-2 border-b pb-1">
                           {fullName}
                        </div>
                        {hasPendingConstraints && (
                            <div className="shrink-0 mb-2 text-[11px] text-sky-700">
                                {PENDING_CONSTRAINTS_LABEL} – מוצגת ברירת המחדל
                            </div>
                        )}
                        {/* Only the table scrolls; the day row stays pinned (inset shadow: collapsed borders don't stick) */}
                        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
                        <table className="w-full text-center border-collapse">
                            <thead>
                                <tr>
                                    <th className="sticky top-0 z-10 border border-slate-200 p-1 text-[10px] bg-slate-50 whitespace-nowrap shadow-[inset_0_-2px_0_0_#94a3b8]">משמרת</th>
                                    {weekDates.map((date: string) => {
                                        const dayName = new Date(date).toLocaleDateString('he-IL', { weekday: 'narrow' });
                                        return <th key={`head-${date}`} className="sticky top-0 z-10 border border-slate-200 p-1 text-[10px] bg-slate-50 min-w-[24px] shadow-[inset_0_-2px_0_0_#94a3b8]">{dayName}'</th>
                                    })}
                                </tr>
                            </thead>
                            <tbody>
                                {shifts.map((shift, shiftIndex) => {
                                    const prevShift = shifts[shiftIndex - 1];
                                    // Same rule as ScheduleGrid: shifts with the same hours read as one block; a thicker line starts a new block
                                    const startsNewBlock = !!prevShift
                                        && (prevShift.start_time !== shift.start_time || prevShift.end_time !== shift.end_time);
                                    const dividerClass = startsNewBlock ? 'border-t-2 border-t-slate-400' : '';

                                    return (
                                    <tr key={`row-${shift.id}`}>
                                        <td className={`border border-slate-200 px-1.5 py-1 text-[10px] font-semibold bg-slate-50 whitespace-nowrap ${dividerClass}`}>{shift.name}</td>
                                        {weekDates.map((date: string) => {
                                            const isAssigned = assignments.some(
                                                a => a.employee_id === emp.id && a.date === date && a.shift_id === shift.id
                                            );
                                            
                                            // 1. Find the specific constraint for this cell (instead of using .some)
                                            const currentConstraint = constraints.find(c => {
                                                const constraintDate = c.date ? c.date.split('T')[0] : '';
                                                return constraintDate === date && Number(c.shift_id) === Number(shift.id);
                                            });
                                            
                                            // 2. The same colors as the constraints board, split on the diagonal for two marks
                                            const isLong = longShifts.some(
                                                m => m.date === date && m.group_id === shift.constraint_group_id
                                            );
                                            const mark = cellMark(currentConstraint?.constraint_type, isLong);

                                            return (
                                                <td 
                                                    key={`cell-${date}-${shift.id}`} 
                                                    title={currentConstraint || isLong ? mark.description : undefined}
                                                    className={`border border-slate-200 p-1 text-[10px] h-6 transition-colors ${mark.cardClasses} ${dividerClass}`}
                                                >
                                                    {isAssigned && <Check size={12} strokeWidth={3} className="mx-auto text-slate-800" />}
                                                </td>
                                            );
                                        })}
                                    </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                        </div>

                        {longShifts.length > 0 && (
                            <div className="shrink-0 mt-2 flex items-center gap-1.5 text-[11px] text-slate-600">
                                <span aria-hidden="true" className="h-3 w-3 rounded-sm bg-violet-400" />
                                יכול משמרת ארוכה (12 שעות)
                            </div>
                        )}

                        {/* Display the weekly note if it exists */}
                        {note && (
                            <div className="shrink-0 max-h-24 overflow-y-auto mt-2 p-2 bg-amber-50 border border-amber-200 rounded text-xs text-slate-700 whitespace-pre-wrap leading-relaxed text-right">
                                <span className="font-bold text-amber-800">הערה: </span>
                                {note}
                            </div>
                        )}
                    </HoverCard.Content>
                    </HoverCard.Portal>
                )}
            </HoverCard.Root>

            {/* 3. The Edit Button */}
            <IconButton
                label="ערוך משמרות והעדפות עובד"
                onClick={() => onEdit(emp.id)}
                className="h-8 w-8 border border-slate-200 bg-white shadow-sm"
            >
                <Edit size={14} />
            </IconButton>

        </div>
        {showPositions && heldPositions.length > 0 && (
            <div className="flex flex-wrap gap-0.5 mt-0.5 px-0.5">
                {heldPositions.map(position => (
                    <PositionBadge key={position.id} position={position} rank={positionRank(emp, position.id)} size="xs" />
                ))}
            </div>
        )}
        </div>
    );
}