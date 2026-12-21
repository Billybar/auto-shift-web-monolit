import { useState } from 'react';
import { DropdownMenu } from 'radix-ui';
import { ArrowDownUp, Check, Search, Tags } from 'lucide-react';
import IconButton from '@/components/ui/IconButton';
import { Input } from '@/components/ui/Input';
import { useStoredChoice } from '@/hooks/useStoredChoice';
import { useStoredFlag } from '@/hooks/useStoredFlag';
import type { Assignment, Employee, Position, ShiftDefinition } from '@/types';
import { MENU_CLASS, MENU_ITEM_CLASS } from './components/menuClasses';
import RoleFilterMenu, { type RoleKey } from './components/RoleFilterMenu';
import type { ScheduleFreeze } from './hooks/useScheduleFreeze';
import EmployeeSidebarRow from './EmployeeSidebarRow';

// The role badges under each employee can be hidden; the choice stays in this browser
const SHOW_BADGES_KEY = 'schedule.sidebar.showPositions';

// The list's order: by name or by shifts this week; the choice stays in this browser
const SORT_KEY = 'schedule.sidebar.sort';
const SORT_ORDERS = ['name', 'shifts'] as const;
type SortOrder = typeof SORT_ORDERS[number];
const SORT_LABELS: Record<SortOrder, string> = { name: 'לפי א-ב', shifts: 'לפי מספר משמרות' };

// The same full name the sidebar row shows
const fullName = (emp: Employee) =>
    emp.user ? `${emp.user.first_name || ''} ${emp.user.last_name || ''}`.trim() : '';

const byName = (a: Employee, b: Employee) => fullName(a).localeCompare(fullName(b), 'he');

function sortEmployees(employees: Employee[], order: SortOrder, assignments: Assignment[]): Employee[] {
    if (order === 'name') return [...employees].sort(byName);
    const counts = new Map<number, number>();
    for (const a of assignments) counts.set(a.employee_id, (counts.get(a.employee_id) ?? 0) + 1);
    // Most shifts first; equal counts by name
    return [...employees].sort((a, b) => (counts.get(b.id) ?? 0) - (counts.get(a.id) ?? 0) || byName(a, b));
}

interface EmployeeSidebarProps {
    employeesMap: Record<number, Employee>;
    // Compact name per employee id (first name, plus last-name letters when first names clash)
    employeeLabels: Map<number, string>;
    // All roles of the location, archived included
    positions: Position[];
    assignments: Assignment[];
    searchQuery: string;
    onSearchChange: (val: string) => void;
    onEditEmployee: (empId: number) => void;
    onEditConstraints: (empId: number) => void;
    shifts: ShiftDefinition[];
    weekDates: string[];
    // Employees who haven't submitted constraints for the week (their week shows their defaults)
    pendingConstraintIds: ReadonlySet<number>;
    // Employees whose week the next auto-assign leaves as it is; a lock on each name
    freeze?: Pick<ScheduleFreeze, 'isEmployeeFrozen' | 'toggleEmployee'>;
}

export default function EmployeeSidebar({
    employeesMap,
    employeeLabels,
    positions,
    assignments,
    searchQuery,
    onSearchChange,
    onEditEmployee,
    onEditConstraints,
    shifts,
    weekDates,
    pendingConstraintIds,
    freeze
}: EmployeeSidebarProps) {
    // Ticked roles (any of them matches); nothing ticked shows everyone
    const [roleFilter, setRoleFilter] = useState<ReadonlySet<RoleKey>>(() => new Set());
    const activePositions = positions.filter(p => p.is_active);
    const activeIds = new Set(activePositions.map(p => p.id));
    // Badges, their toggle and the role filter only matter when there is more than one role
    const hasRoles = activePositions.length > 1;
    const [showBadges, setShowBadges] = useStoredFlag(SHOW_BADGES_KEY, true);
    const [sortOrder, setSortOrder] = useStoredChoice<SortOrder>(SORT_KEY, 'name', SORT_ORDERS);

    // A role archived after it was ticked no longer filters (it would hide everyone)
    const roleKeys = hasRoles ? [...roleFilter].filter(key => key === 'none' || activeIds.has(key)) : [];
    const matchesRoles = (heldActive: number[]) =>
        roleKeys.length === 0 ||
        roleKeys.some(key => (key === 'none' ? heldActive.length === 0 : heldActive.includes(key)));

    // Filter logic moved here! Keeps the main page cleaner.
    const filteredSidebarEmployees = sortEmployees(Object.values(employeesMap).filter(emp => {
        if (!emp.is_active) return false;
        if (!matchesRoles(emp.position_ids.filter(id => activeIds.has(id)))) return false;
        if (searchQuery.trim() === '') return true;
        const empName = emp.user ? `${emp.user.first_name} ${emp.user.last_name}` : '';
        return empName.toLowerCase().includes(searchQuery.toLowerCase());
    }), sortOrder, assignments);

    return (
        // Narrower below 2xl (1536px) so laptop widths leave the grid more room
        <div className="w-44 2xl:w-56 bg-white rounded-xl shadow-sm border border-slate-200 flex flex-col overflow-hidden shrink-0">
            {/* Sidebar Header & Search */}
            <div className="p-2 2xl:p-3 border-b border-slate-200 bg-slate-50 flex flex-col gap-2">
                <div className="flex items-center justify-between">
                    <h3 className="font-bold text-slate-700 text-sm">עובדים</h3>
                    <div className="flex items-center gap-1">
                        <DropdownMenu.Root dir="rtl" modal={false}>
                            <DropdownMenu.Trigger asChild>
                                <IconButton
                                    label={`מיון עובדים: ${SORT_LABELS[sortOrder]}`}
                                    size="sm"
                                    className="data-[state=open]:bg-slate-200 data-[state=open]:text-slate-700"
                                >
                                    <ArrowDownUp size={14} />
                                </IconButton>
                            </DropdownMenu.Trigger>
                            <DropdownMenu.Portal>
                                <DropdownMenu.Content align="start" sideOffset={4} collisionPadding={8} className={MENU_CLASS}>
                                    <DropdownMenu.RadioGroup value={sortOrder} onValueChange={value => setSortOrder(value as SortOrder)}>
                                        {SORT_ORDERS.map(order => (
                                            <DropdownMenu.RadioItem key={order} value={order} className={MENU_ITEM_CLASS}>
                                                <span className="w-3.5 shrink-0">
                                                    <DropdownMenu.ItemIndicator><Check size={14} /></DropdownMenu.ItemIndicator>
                                                </span>
                                                {SORT_LABELS[order]}
                                            </DropdownMenu.RadioItem>
                                        ))}
                                    </DropdownMenu.RadioGroup>
                                </DropdownMenu.Content>
                            </DropdownMenu.Portal>
                        </DropdownMenu.Root>
                        {hasRoles && (
                            <IconButton
                                label={showBadges ? 'הסתרת תפקידים' : 'הצגת תפקידים'}
                                aria-pressed={showBadges}
                                tone={showBadges ? 'primary' : 'neutral'}
                                size="sm"
                                onClick={() => setShowBadges(!showBadges)}
                            >
                                <Tags size={14} />
                            </IconButton>
                        )}
                        <span className="text-xs bg-slate-200 text-slate-600 px-2 py-0.5 rounded-full font-medium">
                            {filteredSidebarEmployees.length}
                        </span>
                    </div>
                </div>
                <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-2 flex items-center pointer-events-none">
                        <Search size={14} className="text-slate-400" />
                    </div>
                    <Input
                        type="search"
                        placeholder="חפש עובד..."
                        aria-label="חיפוש עובד"
                        value={searchQuery}
                        onChange={(e) => onSearchChange(e.target.value)}
                        className="py-1.5 pl-8 pr-2 focus:ring-1"
                    />
                </div>
                {hasRoles && (
                    <RoleFilterMenu positions={activePositions} selected={roleFilter} onChange={setRoleFilter} />
                )}
            </div>

            {/* Draggable Filtered Employee List */}
            <div className="flex-1 overflow-y-auto p-2 2xl:p-3 space-y-1.5">
                {filteredSidebarEmployees.map(emp => (
                    <EmployeeSidebarRow
                        key={`sidebar-emp-${emp.id}`}
                        emp={emp}
                        label={employeeLabels.get(emp.id)}
                        positions={activePositions}
                        showPositions={hasRoles && showBadges}
                        assignments={assignments}
                        onEdit={onEditEmployee}
                        onEditConstraints={onEditConstraints}
                        shifts={shifts}
                        weekDates={weekDates}
                        hasPendingConstraints={pendingConstraintIds.has(emp.id)}
                        isFrozen={freeze?.isEmployeeFrozen(emp.id)}
                        onToggleFreeze={freeze?.toggleEmployee}
                    />
                ))}
            </div>
        </div>
    );
}
