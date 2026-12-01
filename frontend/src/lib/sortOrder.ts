// src/lib/sortOrder.ts
// Reordering a list the server keeps in `sort_order` (roles, shifts)

export interface SortOrderUpdate {
    id: number;
    sortOrder: number;
}

/**
 * Moves the item at `index` one place up (-1) or down (1) and renumbers the list 0, 1, 2, …
 * Returns only the items whose `sort_order` changes, or null when the move leaves the list.
 */
export const reorderUpdates = <T extends { id: number; sort_order: number }>(
    items: T[],
    index: number,
    delta: -1 | 1,
): SortOrderUpdate[] | null => {
    const target = index + delta;
    if (index < 0 || index >= items.length || target < 0 || target >= items.length) return null;
    const reordered = [...items];
    [reordered[index], reordered[target]] = [reordered[target], reordered[index]];
    return reordered
        .map((item, sortOrder) => ({ item, sortOrder }))
        .filter(({ item, sortOrder }) => item.sort_order !== sortOrder)
        .map(({ item, sortOrder }) => ({ id: item.id, sortOrder }));
};

/** The list with the updates applied, sorted by its new order (for an optimistic cache write). */
export const applySortOrder = <T extends { id: number; sort_order: number }>(items: T[], updates: SortOrderUpdate[]): T[] => {
    const next = new Map(updates.map(({ id, sortOrder }) => [id, sortOrder]));
    // Stable sort: items that keep their order (ties) stay where they were
    return items
        .map(item => (next.has(item.id) ? { ...item, sort_order: next.get(item.id)! } : item))
        .sort((a, b) => a.sort_order - b.sort_order);
};
