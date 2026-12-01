// src/features/schedule/hooks/shiftAppearance.ts
import type { ShiftDefinition, ShiftDivider } from '@/types';

// The background colours a shift can take on the board: very pale Tailwind 50 shades, so the chips and
// the red / amber rings stay readable on them. Hex without '#', as the API stores it
export const SHIFT_COLORS: { hex: string; label: string }[] = [
    { hex: 'EFF6FF', label: 'כחול' },   // blue-50
    { hex: 'ECFDF5', label: 'ירוק' },   // emerald-50
    { hex: 'FFFBEB', label: 'צהוב' },   // amber-50
    { hex: 'FFF1F2', label: 'ורוד' },   // rose-50
    { hex: 'F5F3FF', label: 'סגול' },   // violet-50
    { hex: 'F8FAFC', label: 'אפור' },   // slate-50
];

export const SHIFT_DIVIDERS: { value: ShiftDivider; label: string }[] = [
    { value: 'auto', label: 'אוטומטי' },
    { value: 'none', label: 'ללא קו' },
    { value: 'medium', label: 'קו בינוני' },
    { value: 'thick', label: 'קו עבה' },
];

// The thin line is also the one between the roles of a shift
export const THIN_DIVIDER = 'border-t-2 border-t-slate-300';
const MEDIUM_DIVIDER = 'border-t-[3px] border-t-slate-400';
const THICK_DIVIDER = 'border-t-[6px] border-t-slate-400';

const sameHours = (a: ShiftDefinition, b: ShiftDefinition) =>
    a.start_time === b.start_time && a.end_time === b.end_time;

/**
 * The top-border class of `next`'s first row: the line under `shift`, as it chose. `auto` is thick
 * between shifts with different hours and thin between shifts with the same hours, which read as one block.
 */
export function dividerClass(shift: ShiftDefinition, next: ShiftDefinition): string {
    switch (shift.divider_below) {
        case 'none': return THIN_DIVIDER;
        case 'medium': return MEDIUM_DIVIDER;
        case 'thick': return THICK_DIVIDER;
        default: return sameHours(shift, next) ? THIN_DIVIDER : THICK_DIVIDER;
    }
}
