// mobile/src/lib/cellMarks.ts
import type { ConstraintType } from '../types';

/** How a cell's marks look on the constraints board. */
export interface CellMark {
    // The cell's text; a line break puts the two marks of a split cell on their own lines
    label: string;
    // The marks in words, for screen readers
    description: string;
    bgClass: string;
    textClass: string;
    // Two marks: the cell is split on its diagonal, the first color top-left and the second bottom-right
    split?: readonly [string, string];
}

const LONG_DESCRIPTION = 'יכול משמרת ארוכה (12 שעות)';

const MARKS: Record<ConstraintType | 'free', CellMark> = {
    free: { label: 'פנוי', description: 'פנוי', bgClass: 'bg-slate-50 border-gray-200', textClass: 'text-gray-400' },
    cannot_work: {
        label: 'X', description: 'לא יכול', bgClass: 'bg-red-100 border-red-300', textClass: 'text-red-700 font-bold',
    },
    prefer_to: {
        label: 'מעדיף', description: 'מעדיף', bgClass: 'bg-blue-100 border-blue-300', textClass: 'text-blue-700 font-bold',
    },
    must_work: {
        label: 'חייב', description: 'חייב', bgClass: 'bg-green-100 border-green-300', textClass: 'text-green-700 font-bold',
    },
};

// Violet is "can work a long shift". The split colors are Tailwind's blue-100, green-100 and violet-300,
// as the web board uses.
const LONG_COLOR = '#c4b5fd';
const LONG_MARKS: Record<Exclude<ConstraintType, 'cannot_work'> | 'free', CellMark> = {
    free: {
        label: 'ארוכה', description: LONG_DESCRIPTION,
        bgClass: 'bg-violet-300 border-violet-400', textClass: 'text-violet-900 font-bold',
    },
    prefer_to: {
        label: '♥\nארוכה', description: `מעדיף, ${LONG_DESCRIPTION}`,
        bgClass: 'border-violet-400', textClass: 'text-slate-800 font-bold', split: ['#dbeafe', LONG_COLOR],
    },
    must_work: {
        label: 'V\nארוכה', description: `חייב, ${LONG_DESCRIPTION}`,
        bgClass: 'border-violet-400', textClass: 'text-slate-800 font-bold', split: ['#dcfce7', LONG_COLOR],
    },
};

/**
 * The look of a cell with this constraint (undefined when free) and long-shift mark. "Cannot work"
 * wins: such a cell never shows as long.
 */
export const cellMark = (type: ConstraintType | undefined, isLong: boolean): CellMark => {
    if (isLong && type !== 'cannot_work') return LONG_MARKS[type ?? 'free'];
    return MARKS[type ?? 'free'];
};
