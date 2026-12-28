import { describe, expect, it } from 'vitest';

import { testShift } from '@/test/fixtures';
import type { Assignment, ShiftDayDemand } from '@/types';
import { findLongShiftCovers } from './longShiftCover';
import { demandKey } from './useWeeklyDemand';

const DATE = '2026-11-29';
const [M, E, N] = [1, 2, 3];
const ROLE = 5;
const SHIFTS = [
    testShift(M), testShift(E, { start_time: '15:00', end_time: '23:00' }), testShift(N, { start_time: '23:00', end_time: '07:00' }),
];
const OVERLAPPING = [
    testShift(M, { start_time: '06:45', end_time: '15:00' }),
    testShift(E, { start_time: '14:45', end_time: '23:00' }),
    testShift(N, { start_time: '22:45', end_time: '07:00' }),
];
const EVENING = demandKey(E, DATE, ROLE);

const demand = (counts: Record<number, number>, role = ROLE): Record<string, ShiftDayDemand> =>
    Object.fromEntries(Object.entries(counts).map(([shift, required_employees]) => [
        demandKey(Number(shift), DATE, role),
        { shift_id: Number(shift), position_id: role, date: DATE, required_employees, is_override: false },
    ]));
const card = (employee_id: number, shift_id: number, start_time?: string | null, end_time?: string | null, over: Partial<Assignment> = {}): Assignment =>
    ({ employee_id, shift_id, position_id: ROLE, date: DATE, start_time, end_time, ...over });

const ONE_EACH = demand({ [M]: 1, [E]: 1, [N]: 1 });
const LONG_MORNING = card(1, M, '07:00', '19:00');
const LONG_NIGHT = card(2, N, '19:00', '07:00');

describe('findLongShiftCovers', () => {
    it.each([['touching', SHIFTS], ['overlapping', OVERLAPPING]])('a long morning and a long night cover the evening (%s shifts)', (_name, shifts) => {
        expect(findLongShiftCovers(shifts, ONE_EACH, [LONG_MORNING, LONG_NIGHT])).toEqual({
            [EVENING]: [[
                { employeeId: 1, startTime: '07:00', endTime: '19:00' }, { employeeId: 2, startTime: '19:00', endTime: '07:00' },
            ]],
        });
    });

    it('reads hours edited by hand, with the shift own start where only the end is set', () => {
        const covers = findLongShiftCovers(SHIFTS, ONE_EACH, [card(1, M, null, '20:00'), card(2, N, '18:30', '07:00')]);

        expect(covers[EVENING]).toEqual([[
            { employeeId: 1, startTime: '07:00', endTime: '20:00' }, { employeeId: 2, startTime: '18:30', endTime: '07:00' },
        ]]);
    });

    it.each<[string, Assignment[]]>([
        ['regular hours', [card(1, M), card(2, N)]],
        ['only one is long', [LONG_MORNING, card(2, N)]],
        ['hours set back to the shift own', [card(1, M, '07:00', '15:00'), LONG_NIGHT]],
        ['an open hour between them', [card(1, M, '07:00', '18:00'), LONG_NIGHT]],
        ['another role', [LONG_MORNING, card(2, N, '19:00', '07:00', { position_id: 6 })]],
        ['another day', [LONG_MORNING, card(2, N, '19:00', '07:00', { date: '2026-11-30' })]],
        ['the same person on both sides', [LONG_MORNING, card(1, N, '19:00', '07:00')]],
        ['somebody works the evening', [LONG_MORNING, LONG_NIGHT, card(3, E)]],
    ])('covers nothing: %s', (_name, assignments) => {
        expect(findLongShiftCovers(SHIFTS, ONE_EACH, assignments)).toEqual({});
    });

    it('covers one slot per pair, and no more than are empty', () => {
        const pairs = [LONG_MORNING, LONG_NIGHT, card(3, M, '07:00', '19:00'), card(4, N, '19:00', '07:00')];

        expect(findLongShiftCovers(SHIFTS, demand({ [E]: 3 }), pairs)[EVENING]).toHaveLength(2);
        expect(findLongShiftCovers(SHIFTS, demand({ [E]: 1 }), pairs)[EVENING]).toHaveLength(1);
        expect(findLongShiftCovers(SHIFTS, demand({ [E]: 2 }), [LONG_MORNING, LONG_NIGHT])[EVENING]).toHaveLength(1);
    });

    it('uses each card once when two evenings are empty', () => {
        const secondEvening = testShift(4, { start_time: '15:00', end_time: '23:00' });

        const covers = findLongShiftCovers([...SHIFTS, secondEvening], demand({ [E]: 1, 4: 1 }), [LONG_MORNING, LONG_NIGHT]);

        expect(Object.keys(covers)).toEqual([EVENING]);
    });

    it('ignores a shift whose hours are not times', () => {
        const broken = testShift(E, { start_time: 'abc', end_time: '23:00' });

        expect(findLongShiftCovers([SHIFTS[0], broken, SHIFTS[2]], ONE_EACH, [LONG_MORNING, LONG_NIGHT])).toEqual({});
    });
});
