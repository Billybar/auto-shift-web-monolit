import { describe, expect, it } from 'vitest';

import { testShift } from '@/test/fixtures';
import { dividerClass, SHIFT_COLORS } from './shiftAppearance';

const MORNING = testShift(1);
const SECOND_MORNING = testShift(2);
const EVENING = testShift(3, { start_time: '15:00', end_time: '23:00', category: 'evening' });

describe('dividerClass', () => {
    it('draws the thick line on auto between shifts with different hours', () => {
        expect(dividerClass(MORNING, EVENING)).toBe('border-t-[6px] border-t-slate-400');
    });

    it('draws the thin line on auto between shifts with the same hours', () => {
        expect(dividerClass(MORNING, SECOND_MORNING)).toBe('border-t-2 border-t-slate-300');
    });

    it('draws the line the shift chose, whatever the hours', () => {
        expect(dividerClass({ ...MORNING, divider_below: 'none' }, EVENING)).toBe('border-t-2 border-t-slate-300');
        expect(dividerClass({ ...MORNING, divider_below: 'medium' }, EVENING)).toBe('border-t-[3px] border-t-slate-400');
        expect(dividerClass({ ...MORNING, divider_below: 'thick' }, SECOND_MORNING)).toBe('border-t-[6px] border-t-slate-400');
    });
});

describe('SHIFT_COLORS', () => {
    it('offers 6 distinct colours as the API stores them', () => {
        expect(SHIFT_COLORS).toHaveLength(6);
        expect(new Set(SHIFT_COLORS.map(c => c.hex)).size).toBe(6);
        SHIFT_COLORS.forEach(({ hex }) => expect(hex).toMatch(/^[0-9A-F]{6}$/));
    });
});
