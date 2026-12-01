// src/features/schedule/hooks/useShiftOrder.ts
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { invalidateLocationShifts, shiftDefinitionsQuery } from '@/api/queries';
import { updateShiftDefinition } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import { applySortOrder, reorderUpdates } from '@/lib/sortOrder';
import type { SortOrderUpdate } from '@/lib/sortOrder';
import type { ShiftDefinition } from '@/types';

interface MoveRequest {
    // The shift the user moved, shown as busy
    shiftId: number;
    updates: SortOrderUpdate[];
}

/**
 * Moves a shift one row up or down on the board. The order is the location's, saved on the shifts
 * (`sort_order`), so the demand template and the shift list follow it too. The board moves at once;
 * a failure shows a toast and the refetch puts back what the server has.
 */
export function useShiftOrder(locationId: number | null, shifts: ShiftDefinition[]) {
    const queryClient = useQueryClient();

    const mutation = useMutation({
        mutationFn: ({ updates }: MoveRequest) =>
            Promise.all(updates.map(({ id, sortOrder }) => updateShiftDefinition(id, { sort_order: sortOrder }))),
        onMutate: async ({ updates }) => {
            const { queryKey } = shiftDefinitionsQuery(locationId);
            // A refetch in flight would land on top of the new order with the old one
            await queryClient.cancelQueries({ queryKey });
            const previous = queryClient.getQueryData(queryKey);
            queryClient.setQueryData(queryKey, prev => (prev ? applySortOrder(prev, updates) : prev));
            return { previous };
        },
        onError: (error, _request, context) => {
            notify.error(error, 'שינוי סדר המשמרות נכשל');
            // Back to the order before the move until the refetch says what was saved
            if (context?.previous) queryClient.setQueryData(shiftDefinitionsQuery(locationId).queryKey, context.previous);
        },
        // Some updates may have landed before one failed, so refresh either way
        onSettled: () => (locationId ? invalidateLocationShifts(queryClient, locationId) : undefined),
    });

    /** Moves the shift one place up (-1) or down (1). Ignored past either end and while a move runs. */
    const move = (shiftId: number, delta: -1 | 1) => {
        if (!locationId || mutation.isPending) return;
        const updates = reorderUpdates(shifts, shifts.findIndex(s => s.id === shiftId), delta);
        if (!updates) return;
        mutation.mutate({ shiftId, updates });
    };

    return {
        move,
        movingId: mutation.isPending ? mutation.variables.shiftId : null,
    };
}
