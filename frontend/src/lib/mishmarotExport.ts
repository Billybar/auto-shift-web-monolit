// What the export to Mishmarot would put on its board: AutoShift's saved week against the board the browser
// extension read. Pure functions; the extension checks every place again when it fills it.
import type { Assignment, Employee, ShiftDefinition } from '@/types';
import type { MishmarotBoard, MishmarotBoardRow, MishmarotPlacement } from './mishmarotExtension';

/** Which rows of the board (by `shiftId`) take a shift in a role: the user's choice, by `rowLinkKey`. */
export type RowLinks = Record<string, string[]>;

/** A shift and role that somebody works in the week. */
export interface WorkedRole {
    key: string;
    shift: ShiftDefinition;
    positionId: number;
}

export type NotPlacedReason =
    | 'no_mishmarot_id'  // the employee has no Mishmarot number in AutoShift
    | 'not_on_board'     // the number isn't among the board's employees
    | 'no_row'           // no row takes the shift
    | 'busy'             // Mishmarot has them in another shift that day
    | 'no_free_place';   // the rows' places are full that day, or there are none

export interface ExportItem {
    assignment: Assignment;
    shift: ShiftDefinition;
    // The board's row: the one they are in or will be in, or the one that keeps them busy
    rowName?: string;
    reason?: NotPlacedReason;
}

export interface PlannedPlacement extends ExportItem {
    placement: MishmarotPlacement;
    // The hours in AutoShift, when the board's are others: only the user can set them there
    ownHours: { start: string; end: string } | null;
}

/** Somebody on the board that AutoShift doesn't have in that shift. */
export interface BoardOnlyItem {
    employeeId: string;
    date: string;
    rowName: string;
}

export interface MishmarotExportPlan {
    toAdd: PlannedPlacement[];
    already: ExportItem[];
    notPlaced: ExportItem[];
    boardOnly: BoardOnlyItem[];
}

export const rowLinkKey = (shiftId: number, positionId: number): string => `${shiftId}:${positionId}`;

/** '6:45' and '06:45:00' as '06:45'. */
const hourOf = (time: string): string => {
    const [hours = '', minutes = ''] = time.split(':');
    return `${hours.padStart(2, '0')}:${minutes}`;
};

/** The rows that can hold somebody this week; the others are headings and absences. */
export const staffedRows = (board: MishmarotBoard): MishmarotBoardRow[] =>
    board.rows.filter(row => row.days.some(day => day.places.length > 0));

/** The staffed rows as the user picks them: those with the same name and hours (e.g. two guards) are one choice. */
export const rowChoices = (board: MishmarotBoard): { label: string; shiftIds: string[] }[] => {
    const choices = new Map<string, string[]>();
    for (const row of staffedRows(board)) {
        const day = row.days.find(({ places }) => places.length > 0)!;
        const label = `${row.name} (${hourOf(day.start)}–${hourOf(day.end)})`;
        choices.set(label, [...(choices.get(label) ?? []), row.shiftId]);
    }
    return [...choices].map(([label, shiftIds]) => ({ label, shiftIds }));
};

/** The rows with exactly the shift's hours. `isClear` when they are all the same shift by name, so nobody has to choose. */
export const suggestRows = (shift: ShiftDefinition, board: MishmarotBoard): { shiftIds: string[]; isClear: boolean } => {
    const rows = staffedRows(board).filter(row => row.days.some(day => day.places.length > 0
        && hourOf(day.start) === hourOf(shift.start_time) && hourOf(day.end) === hourOf(shift.end_time)));
    return { shiftIds: rows.map(row => row.shiftId), isClear: new Set(rows.map(row => row.name)).size === 1 };
};

/** The shifts and roles worked in the week, in the shifts' order. */
export const workedRoles = (assignments: Assignment[], shifts: ShiftDefinition[]): WorkedRole[] =>
    shifts.flatMap(shift => {
        const positionIds = new Set(assignments.filter(a => a.shift_id === shift.id).map(a => a.position_id));
        return [...positionIds].map(positionId => ({ key: rowLinkKey(shift.id, positionId), shift, positionId }));
    });

/** The user's choice for a shift and role, or null when there is none for the rows this board has. */
const chosenRows = (key: string, board: MishmarotBoard, links: RowLinks): string[] | null => {
    const chosen = links[key];
    if (!chosen) return null;
    const existing = chosen.filter(id => board.rows.some(row => row.shiftId === id));
    // An empty choice is "don't export"; one whose rows are all gone has to be made again
    return existing.length > 0 || chosen.length === 0 ? existing : null;
};

/** Every worked role's rows (the user's choice, else the suggestion), and whether some still need the user. */
export const resolveRowLinks = (
    roles: WorkedRole[], board: MishmarotBoard, links: RowLinks,
): { links: RowLinks; needsChoice: boolean } => {
    let needsChoice = false;
    const resolved: RowLinks = {};
    for (const { key, shift } of roles) {
        const chosen = chosenRows(key, board, links);
        const suggestion = suggestRows(shift, board);
        if (!chosen && !suggestion.isClear) needsChoice = true;
        resolved[key] = chosen ?? suggestion.shiftIds;
    }
    return { links: resolved, needsChoice };
};

/** What to add to the board, what is there already, and who can't be placed and why. */
export function planMishmarotExport(
    assignments: Assignment[],
    employees: Employee[],
    shifts: ShiftDefinition[],
    board: MishmarotBoard,
    links: RowLinks,
): MishmarotExportPlan {
    const plan: MishmarotExportPlan = { toAdd: [], already: [], notPlaced: [], boardOnly: [] };
    const shiftOf = new Map(shifts.map(shift => [shift.id, shift]));
    const numberOf = new Map(employees.map(employee => [employee.id, employee.mishmarot_id?.trim() ?? '']));
    const onBoard = new Set(board.employees);
    const rowOf = new Map(board.rows.map(row => [row.shiftId, row]));
    const dayOf = (rowId: string, date: string) => rowOf.get(rowId)?.days.find(day => day.date === date);
    const rowsFor = (a: Assignment) => links[rowLinkKey(a.shift_id, a.position_id)] ?? [];

    // Every placement on the board, by employee and day. One is taken off once AutoShift has it too
    const placed: { employeeId: string; date: string; rowId: string; matched: boolean }[] = board.rows.flatMap(row =>
        row.days.flatMap(({ date, places }) => places.flatMap(employeeId =>
            (employeeId === null ? [] : [{ employeeId, date, rowId: row.shiftId, matched: false }]))));

    const waiting: { item: ExportItem; employeeId: string }[] = [];
    for (const assignment of assignments) {
        const shift = shiftOf.get(assignment.shift_id);
        if (!shift) continue;
        const item: ExportItem = { assignment, shift };
        const employeeId = numberOf.get(assignment.employee_id) ?? '';
        const rows = rowsFor(assignment);
        const there = placed.find(p => !p.matched && employeeId !== '' && p.employeeId === employeeId
            && p.date === assignment.date && rows.includes(p.rowId));
        if (there) {
            there.matched = true;
            plan.already.push({ ...item, rowName: rowOf.get(there.rowId)?.name });
        } else if (!employeeId) plan.notPlaced.push({ ...item, reason: 'no_mishmarot_id' });
        else if (rows.length === 0) plan.notPlaced.push({ ...item, reason: 'no_row' });
        else if (!onBoard.has(employeeId)) plan.notPlaced.push({ ...item, reason: 'not_on_board' });
        else waiting.push({ item, employeeId });
    }

    const free = new Map<string, number>();
    const freeKey = (rowId: string, date: string) => `${rowId}|${date}`;
    for (const row of board.rows) {
        for (const { date, places } of row.days) {
            free.set(freeKey(row.shiftId, date), places.filter(place => place === null).length);
        }
    }

    // Those with fewer rows to go to choose first, so nobody takes the only place of another
    waiting.sort((a, b) => rowsFor(a.item.assignment).length - rowsFor(b.item.assignment).length);
    for (const { item, employeeId } of waiting) {
        const { assignment, shift } = item;
        const { date } = assignment;
        // All the rows AutoShift has them in that day: a second shift there isn't a clash
        const knownShiftIds = [...new Set(assignments
            .filter(a => a.employee_id === assignment.employee_id && a.date === date).flatMap(rowsFor))];
        const clash = placed.find(p => p.employeeId === employeeId && p.date === date && !knownShiftIds.includes(p.rowId));
        if (clash) {
            plan.notPlaced.push({ ...item, reason: 'busy', rowName: rowOf.get(clash.rowId)?.name });
            continue;
        }
        const taken = plan.toAdd.filter(p => p.placement.employeeId === employeeId && p.placement.date === date)
            .map(p => p.placement.shiftId);
        const rowId = rowsFor(assignment).find(id => (free.get(freeKey(id, date)) ?? 0) > 0 && !taken.includes(id)
            && !placed.some(p => p.employeeId === employeeId && p.date === date && p.rowId === id));
        if (!rowId) {
            plan.notPlaced.push({ ...item, reason: 'no_free_place' });
            continue;
        }
        free.set(freeKey(rowId, date), free.get(freeKey(rowId, date))! - 1);
        const start = hourOf(assignment.start_time || shift.start_time);
        const end = hourOf(assignment.end_time || shift.end_time);
        const day = dayOf(rowId, date)!;
        plan.toAdd.push({
            ...item,
            rowName: rowOf.get(rowId)?.name,
            placement: { shiftId: rowId, date, employeeId, knownShiftIds },
            ownHours: hourOf(day.start) === start && hourOf(day.end) === end ? null : { start, end },
        });
    }

    plan.boardOnly = placed.filter(p => !p.matched)
        .map(({ employeeId, date, rowId }) => ({ employeeId, date, rowName: rowOf.get(rowId)?.name ?? '' }));
    const byDate = <T extends { date: string }>(a: T, b: T) => a.date.localeCompare(b.date);
    plan.toAdd.sort((a, b) => byDate(a.assignment, b.assignment));
    plan.notPlaced.sort((a, b) => byDate(a.assignment, b.assignment));
    plan.boardOnly.sort(byDate);
    return plan;
}
