// src/features/positions/positionRank.ts
import type { Employee, PositionRank } from '@/types';

// Best first: the order of the medals (I gold, II silver, III copper)
export const RANKS: PositionRank[] = ['primary', 'secondary', 'other'];

// Roman numerals, so a rank never reads as a count (of shifts, employees, ...)
export const RANK_SYMBOL: Record<PositionRank, string> = { primary: 'I', secondary: 'II', other: 'III' };

export const RANK_LABEL: Record<PositionRank, string> = { primary: 'ראשי', secondary: 'משני', other: 'אחר' };

// What each rank means to auto-assign, for the legend and the medals' tooltips
export const RANK_HINT: Record<PositionRank, string> = {
    primary: 'ראשי: השיבוץ האוטומטי מעדיף אותו',
    secondary: 'משני: כשאין מקום בתפקיד הראשי',
    other: 'אחר: העדיפות הנמוכה ביותר',
};

/** The rank of one of the employee's roles: primary, other, or secondary (every other role they hold). */
export function positionRank(employee: Pick<Employee, 'primary_position_id' | 'other_position_ids'>, positionId: number): PositionRank {
    if (positionId === employee.primary_position_id) return 'primary';
    return employee.other_position_ids.includes(positionId) ? 'other' : 'secondary';
}
