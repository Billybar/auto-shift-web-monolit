// src/features/constraints/hooks/cellMarks.ts
import type { ConstraintType } from '@/types';

/** How a cell's marks look, on the constraints board and in the schedule's hover card. */
export interface CellMark {
    // The board cell's text
    label: string;
    // The marks in words, for the hover card's cells, which have no text
    description: string;
    // The board cell's colours
    boardClasses: string;
    // The hover card cell's colours
    cardClasses: string;
}

const LONG_DESCRIPTION = 'יכול משמרת ארוכה (12 שעות)';

const MARKS: Record<ConstraintType | 'free', CellMark> = {
    free: {
        label: 'פנוי', description: 'פנוי',
        boardClasses: 'bg-white text-slate-400 hover:bg-slate-100', cardClasses: 'bg-white',
    },
    cannot_work: {
        label: 'X לא יכול', description: 'לא יכול',
        boardClasses: 'bg-red-100 text-red-700 border-red-300 font-bold', cardClasses: 'bg-red-200',
    },
    must_work: {
        label: 'V חייב', description: 'חייב',
        boardClasses: 'bg-green-100 text-green-700 border-green-300 font-bold', cardClasses: 'bg-green-200',
    },
    prefer_to: {
        label: '♥ מעדיף', description: 'מעדיף',
        boardClasses: 'bg-blue-100 text-blue-700 border-blue-300 font-bold', cardClasses: 'bg-blue-200',
    },
};

// Violet is "can work a long shift". Beside another mark the cell is split on its diagonal, half each.
// The classes are written in full because Tailwind finds them by reading the source.
const LONG_MARKS: Record<Exclude<ConstraintType, 'cannot_work'> | 'free', CellMark> = {
    free: {
        label: 'ארוכה', description: LONG_DESCRIPTION,
        boardClasses: 'bg-violet-300 text-violet-900 border-violet-400 font-bold', cardClasses: 'bg-violet-400',
    },
    must_work: {
        label: 'V + ארוכה', description: `חייב, ${LONG_DESCRIPTION}`,
        boardClasses: 'bg-[linear-gradient(to_bottom_right,theme(colors.green.100)_50%,theme(colors.violet.300)_50%)] text-slate-800 border-violet-400 font-bold',
        cardClasses: 'bg-[linear-gradient(to_bottom_right,theme(colors.green.200)_50%,theme(colors.violet.400)_50%)]',
    },
    prefer_to: {
        label: '♥ + ארוכה', description: `מעדיף, ${LONG_DESCRIPTION}`,
        boardClasses: 'bg-[linear-gradient(to_bottom_right,theme(colors.blue.100)_50%,theme(colors.violet.300)_50%)] text-slate-800 border-violet-400 font-bold',
        cardClasses: 'bg-[linear-gradient(to_bottom_right,theme(colors.blue.200)_50%,theme(colors.violet.400)_50%)]',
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
