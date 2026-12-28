// Shift hours as minutes of the work day, read the same way as app/core/shift_timing.py

export const MINUTES_PER_DAY = 24 * 60;
// The work day starts at 04:00: a shift starting earlier is the night after its day
const WORK_DAY_START = 4 * 60;

/** From start to end, in minutes after 00:00 of the shift's day. */
export interface Span {
    start: number;
    end: number;
}

type Hours = { start_time?: string | null; end_time?: string | null };

/** Minutes after midnight of an HH:MM time; NaN for anything else. */
const toMinutes = (hhmm: string | null | undefined): number => {
    const [hours, minutes] = (hhmm ?? '').split(':').map(Number);
    return hours * 60 + minutes;
};

const workDayStart = (clock: number) => (clock < WORK_DAY_START ? clock + MINUTES_PER_DAY : clock);

/** The shift's hours; null when they aren't HH:MM. */
export const shiftSpan = (shift: Hours): Span | null => {
    const clockStart = toMinutes(shift.start_time);
    const clockEnd = toMinutes(shift.end_time);
    if (Number.isNaN(clockStart) || Number.isNaN(clockEnd)) return null;
    const start = workDayStart(clockStart);
    return { start, end: start + ((clockEnd - clockStart + MINUTES_PER_DAY) % MINUTES_PER_DAY) };
};

/** A card's hours: its shift's, with the card's own start and end where it has them (placement_span in the backend). */
export const cardSpan = (shift: Span, card: Hours): Span => {
    const ownStart = toMinutes(card.start_time);
    const ownEnd = toMinutes(card.end_time);
    const start = Number.isNaN(ownStart) ? shift.start : workDayStart(ownStart);
    if (Number.isNaN(ownEnd)) {
        return { start, end: start === shift.start ? shift.end : start + (shift.end - shift.start) };
    }
    // The end is the first time at that clock after the start; an end equal to the start keeps the shift's
    const duration = (ownEnd - start + 2 * MINUTES_PER_DAY) % MINUTES_PER_DAY;
    return { start, end: duration ? start + duration : shift.end };
};
