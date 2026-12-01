// @vitest-environment node
import { describe, expect, it } from 'vitest';

import { applySortOrder, reorderUpdates } from './sortOrder';

const item = (id: number, sortOrder: number) => ({ id, sort_order: sortOrder });

describe('reorderUpdates', () => {
    const items = [item(1, 0), item(2, 1), item(3, 2)];

    it('swaps an item with the one above it', () => {
        expect(reorderUpdates(items, 2, -1)).toEqual([
            { id: 3, sortOrder: 1 },
            { id: 2, sortOrder: 2 },
        ]);
    });

    it('swaps an item with the one below it', () => {
        expect(reorderUpdates(items, 0, 1)).toEqual([
            { id: 2, sortOrder: 0 },
            { id: 1, sortOrder: 1 },
        ]);
    });

    it("renumbers items whose stored order doesn't match the list", () => {
        // Older rows may share or skip numbers (every shift starts at 0)
        const gappy = [item(1, 0), item(2, 5), item(3, 5)];

        expect(reorderUpdates(gappy, 0, 1)).toEqual([
            { id: 2, sortOrder: 0 },
            { id: 1, sortOrder: 1 },
            { id: 3, sortOrder: 2 },
        ]);
    });

    it('refuses a move past either end', () => {
        expect(reorderUpdates(items, 0, -1)).toBeNull();
        expect(reorderUpdates(items, 2, 1)).toBeNull();
        expect(reorderUpdates([], 0, 1)).toBeNull();
    });
});

describe('applySortOrder', () => {
    it('gives the list in its new order', () => {
        // A location that never reordered: all 0, listed by the hours
        const untouched = [item(1, 0), item(2, 0), item(3, 0)];
        const updates = reorderUpdates(untouched, 2, -1)!;

        expect(applySortOrder(untouched, updates)).toEqual([item(1, 0), item(3, 1), item(2, 2)]);
    });

    it("doesn't change the list it was given", () => {
        const items = [item(1, 0), item(2, 1)];

        applySortOrder(items, [{ id: 1, sortOrder: 1 }, { id: 2, sortOrder: 0 }]);

        expect(items).toEqual([item(1, 0), item(2, 1)]);
    });
});
