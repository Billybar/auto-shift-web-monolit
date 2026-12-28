// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { cellMark } from './cellMarks';

describe('cellMark', () => {
    it('shows the constraint alone when the cell is not long', () => {
        expect(cellMark(undefined, false).label).toBe('פנוי');
        expect(cellMark('cannot_work', false).label).toBe('X לא יכול');
        expect(cellMark('prefer_to', false).label).toBe('♥ מעדיף');
        expect(cellMark('must_work', false).label).toBe('V חייב');
    });

    it('fills a cell that is only long with violet', () => {
        const mark = cellMark(undefined, true);

        expect(mark.label).toBe('ארוכה');
        expect(mark.boardClasses).toContain('bg-violet-');
        expect(mark.cardClasses).toContain('bg-violet-');
    });

    it.each([
        ['prefer_to', '♥ + ארוכה', 'blue'],
        ['must_work', 'V + ארוכה', 'green'],
    ] as const)('splits a %s cell that is also long between its two colors', (type, label, color) => {
        const mark = cellMark(type, true);

        expect(mark.label).toBe(label);
        for (const classes of [mark.boardClasses, mark.cardClasses]) {
            expect(classes).toMatch(new RegExp(`linear-gradient\\(to_bottom_right,.*${color}.*_50%,.*violet.*_50%\\)`));
        }
    });

    it('never shows a "cannot work" cell as long', () => {
        expect(cellMark('cannot_work', true)).toBe(cellMark('cannot_work', false));
    });
});
