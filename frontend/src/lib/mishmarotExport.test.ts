import { describe, expect, it } from 'vitest';

import { testEmployee, testShift } from '@/test/fixtures';
import type { Assignment } from '@/types';
import { planMishmarotExport, resolveRowLinks, rowChoices, rowLinkKey, workedRoles, type RowLinks } from './mishmarotExport';
import type { MishmarotBoard, MishmarotBoardRow } from './mishmarotExtension';

const SUNDAY = '2026-11-01';
const MONDAY = '2026-11-02';
const GUARD = 1;
const MORNING = testShift(1, { name: 'בוקר', start_time: '06:45', end_time: '15:00' });
const NIGHT = testShift(3, { name: 'לילה', start_time: '22:45', end_time: '07:00' });
const SHIFTS = [MORNING, NIGHT];
// Numbers as Mishmarot writes them: text, which may start with 0
const DANA = testEmployee(1, { mishmarot_id: '0101' });
const ROI = testEmployee(2, { mishmarot_id: ' 102 ' });
const GAL = testEmployee(3, { mishmarot_id: '103' });
const EMPLOYEES = [DANA, ROI, GAL];

const row = (shiftId: string, name: string, hours: [string, string], sunday: (string | null)[], monday: (string | null)[] = []): MishmarotBoardRow => ({
    shiftId, name,
    days: [SUNDAY, MONDAY].map((date, i) => ({ date, start: hours[0], end: hours[1], places: i === 0 ? sunday : monday })),
});
const board = (...rows: MishmarotBoardRow[]): MishmarotBoard =>
    ({ groupId: '1', savesByItself: false, rows, employees: ['0101', '102', '103', '900'] });
const works = (employee: { id: number }, shift: { id: number }, date = SUNDAY, extra: Partial<Assignment> = {}): Assignment =>
    ({ employee_id: employee.id, shift_id: shift.id, position_id: GUARD, date, ...extra });

const MORNING_HOURS: [string, string] = ['06:45', '15:00'];
const NIGHT_HOURS: [string, string] = ['22:45', '07:00'];

/** The plan with the rows found by hours, or by `links`. */
const planOf = (assignments: Assignment[], onBoard: MishmarotBoard, links: RowLinks = {}) => {
    const resolved = resolveRowLinks(workedRoles(assignments, SHIFTS), onBoard, links);
    return planMishmarotExport(assignments, EMPLOYEES, SHIFTS, onBoard, resolved.links);
};

describe('planMishmarotExport', () => {
    it('spreads a shift over two rows with the same hours', () => {
        const plan = planOf([works(DANA, MORNING), works(ROI, MORNING)],
            board(row('877', 'מאבטח בוקר', MORNING_HOURS, [null]), row('878', 'מאבטח בוקר', MORNING_HOURS, [null])));
        expect(plan.toAdd.map(({ placement }) => placement)).toEqual([
            { shiftId: '877', date: SUNDAY, employeeId: '0101', knownShiftIds: ['877', '878'] },
            { shiftId: '878', date: SUNDAY, employeeId: '102', knownShiftIds: ['877', '878'] },
        ]);
        expect(plan.toAdd.every(({ ownHours }) => ownHours === null)).toBe(true);
        expect(plan.notPlaced).toEqual([]);
    });

    it('leaves who is already there, in any of the rows, and lists who is only in Mishmarot', () => {
        const plan = planOf([works(DANA, MORNING)],
            board(row('877', 'מאבטח בוקר', MORNING_HOURS, ['900']), row('878', 'מאבטח בוקר', MORNING_HOURS, ['0101'])));
        expect(plan.toAdd).toEqual([]);
        expect(plan.already).toHaveLength(1);
        expect(plan.boardOnly).toEqual([{ employeeId: '900', date: SUNDAY, rowName: 'מאבטח בוקר' }]);
    });

    it('matches a night shift on the day it starts', () => {
        const plan = planOf([works(DANA, NIGHT, MONDAY)], board(row('882', 'לילה', NIGHT_HOURS, [null], [null])));
        expect(plan.toAdd[0].placement).toMatchObject({ shiftId: '882', date: MONDAY });
    });

    it('says why somebody cannot be placed', () => {
        const noNumber = testEmployee(4);
        const stranger = testEmployee(5, { mishmarot_id: '555' });
        const evening = testShift(2, { start_time: '14:45', end_time: '23:00' });
        const assignments = [works(noNumber, MORNING), works(stranger, MORNING), works(DANA, evening), works(ROI, MORNING), works(GAL, MORNING)];
        const shifts = [MORNING, evening, NIGHT];
        const onBoard = board(row('877', 'בוקר', MORNING_HOURS, ['900']), row('882', 'לילה', NIGHT_HOURS, ['102']));
        const { links } = resolveRowLinks(workedRoles(assignments, shifts), onBoard, {});
        const plan = planMishmarotExport(assignments, [...EMPLOYEES, noNumber, stranger], shifts, onBoard, links);

        const reasons = Object.fromEntries(plan.notPlaced.map(item => [item.assignment.employee_id, item.reason]));
        expect(reasons).toEqual({
            [noNumber.id]: 'no_mishmarot_id', [stranger.id]: 'not_on_board', [DANA.id]: 'no_row', [ROI.id]: 'busy', [GAL.id]: 'no_free_place',
        });
        expect(plan.notPlaced.find(({ reason }) => reason === 'busy')?.rowName).toBe('לילה');
        expect(plan.toAdd).toEqual([]);
    });

    it('has no free place on a day the row is not staffed', () => {
        const plan = planOf([works(DANA, MORNING, MONDAY)], board(row('877', 'בוקר', MORNING_HOURS, [null], [])));
        expect(plan.notPlaced[0].reason).toBe('no_free_place');
    });

    it('does not take the second shift of a day for a clash', () => {
        const plan = planOf([works(DANA, MORNING), works(DANA, NIGHT)],
            board(row('877', 'בוקר', MORNING_HOURS, ['0101']), row('882', 'לילה', NIGHT_HOURS, [null])));
        expect(plan.already).toHaveLength(1);
        expect(plan.toAdd[0].placement).toMatchObject({ shiftId: '882', knownShiftIds: ['877', '882'] });
    });

    it('keeps the only place of whoever has no other row', () => {
        const SUPERVISOR = 2;
        const plan = planOf([works(DANA, MORNING), works(ROI, MORNING, SUNDAY, { position_id: SUPERVISOR })],
            board(row('1', 'א', MORNING_HOURS, [null]), row('2', 'ב', MORNING_HOURS, [null])),
            { [rowLinkKey(1, GUARD)]: ['1', '2'], [rowLinkKey(1, SUPERVISOR)]: ['1'] });
        expect(plan.notPlaced).toEqual([]);
        expect(plan.toAdd.map(({ placement: { employeeId, shiftId } }) => [employeeId, shiftId]).sort())
            .toEqual([['0101', '2'], ['102', '1']]);
    });

    it('marks hours the board does not have', () => {
        const onBoard = board(row('877', 'בוקר', MORNING_HOURS, [null, null]));
        const plan = planOf([works(DANA, MORNING, SUNDAY, { start_time: '08:00:00' }), works(ROI, MORNING)], onBoard);
        expect(plan.toAdd.map(({ ownHours }) => ownHours)).toEqual([{ start: '08:00', end: '15:00' }, null]);
    });
});

describe('resolveRowLinks', () => {
    const roles = workedRoles([works(DANA, MORNING)], SHIFTS);
    const key = rowLinkKey(MORNING.id, GUARD);
    const same = board(row('877', 'מאבטח', MORNING_HOURS, [null]), row('878', 'מאבטח', MORNING_HOURS, [null]));
    const different = board(row('877', 'מאבטח', MORNING_HOURS, [null]), row('879', 'סייר', MORNING_HOURS, [null]));

    it('goes by the hours when the rows are the same shift', () => {
        expect(resolveRowLinks(roles, same, {})).toEqual({ links: { [key]: ['877', '878'] }, needsChoice: false });
    });

    it('asks when the rows differ by name, or none has the hours', () => {
        expect(resolveRowLinks(roles, different, {}).needsChoice).toBe(true);
        expect(resolveRowLinks(roles, board(row('1', 'x', NIGHT_HOURS, [null])), {})).toEqual({ links: { [key]: [] }, needsChoice: true });
    });

    it('ignores rows without places, such as absences', () => {
        const withAbsence = board(row('877', 'מאבטח', MORNING_HOURS, [null]), row('990', 'חופש', MORNING_HOURS, []));
        expect(resolveRowLinks(roles, withAbsence, {})).toEqual({ links: { [key]: ['877'] }, needsChoice: false });
    });

    it("keeps the user's choice, also not to export, until its rows are gone", () => {
        expect(resolveRowLinks(roles, different, { [key]: ['879', 'gone'] })).toEqual({ links: { [key]: ['879'] }, needsChoice: false });
        expect(resolveRowLinks(roles, different, { [key]: [] })).toEqual({ links: { [key]: [] }, needsChoice: false });
        expect(resolveRowLinks(roles, different, { [key]: ['gone'] }).needsChoice).toBe(true);
    });

    it('offers rows of the same name and hours as one choice', () => {
        expect(rowChoices(same)).toEqual([{ label: 'מאבטח (06:45–15:00)', shiftIds: ['877', '878'] }]);
        expect(rowChoices(different)).toHaveLength(2);
    });
});
