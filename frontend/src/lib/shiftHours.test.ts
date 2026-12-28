import { describe, expect, it } from 'vitest';

import { cardSpan, shiftSpan } from './shiftHours';

const at = (hours: number, minutes = 0) => hours * 60 + minutes;

describe('shiftSpan', () => {
    it('runs past midnight, and puts a start before 04:00 on the night after its day', () => {
        expect(shiftSpan({ start_time: '23:00', end_time: '07:00' })).toEqual({ start: at(23), end: at(31) });
        expect(shiftSpan({ start_time: '00:00', end_time: '08:00' })).toEqual({ start: at(24), end: at(32) });
    });

    it('is null for hours that are not HH:MM', () => {
        expect(shiftSpan({ start_time: 'abc', end_time: '15:00' })).toBeNull();
        expect(shiftSpan({ start_time: '07:00', end_time: null })).toBeNull();
    });
});

describe('cardSpan', () => {
    const night = { start: at(23), end: at(31) };

    it.each([
        ['no hours of its own', {}, night],
        ['both', { start_time: '19:00', end_time: '07:00' }, { start: at(19), end: at(31) }],
        ['only an end', { end_time: '09:00' }, { start: at(23), end: at(33) }],
        // Like the backend: without an end it keeps the shift's length
        ['only a start', { start_time: '19:00' }, { start: at(19), end: at(27) }],
        ['an end equal to the start', { start_time: '19:00', end_time: '19:00' }, { start: at(19), end: at(31) }],
        ['a start after midnight', { start_time: '01:00', end_time: '07:00' }, { start: at(25), end: at(31) }],
    ])('%s', (_name, card, span) => {
        expect(cardSpan(night, card)).toEqual(span);
    });
});
