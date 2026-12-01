// src/features/schedule/hooks/useShiftAppearance.ts
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { invalidateLocationShifts, shiftDefinitionsQuery } from '@/api/queries';
import { updateShiftDefinition } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import type { ShiftDefinition } from '@/types';

// What the shift menu changes; color null clears it
export type ShiftAppearancePatch = Partial<Pick<ShiftDefinition, 'divider_below' | 'color'>>;

interface AppearanceRequest {
    shiftId: number;
    patch: ShiftAppearancePatch;
}

/**
 * Saves a shift's look on the board: the line under it and its background colour. Both are the
 * location's, saved on the shift, so everyone sees the same board. The board changes at once; a
 * failure shows a toast and puts back what the server has.
 */
export function useShiftAppearance(locationId: number | null) {
    const queryClient = useQueryClient();

    const mutation = useMutation({
        mutationFn: ({ shiftId, patch }: AppearanceRequest) => updateShiftDefinition(shiftId, patch),
        onMutate: async ({ shiftId, patch }) => {
            const { queryKey } = shiftDefinitionsQuery(locationId);
            // A refetch in flight would land on top of the change with the old look
            await queryClient.cancelQueries({ queryKey });
            const previous = queryClient.getQueryData(queryKey);
            queryClient.setQueryData(queryKey, prev => prev?.map(s => (s.id === shiftId ? { ...s, ...patch } : s)));
            return { previous };
        },
        onError: (error, _request, context) => {
            notify.error(error, 'שמירת עיצוב המשמרת נכשלה');
            if (context?.previous) queryClient.setQueryData(shiftDefinitionsQuery(locationId).queryKey, context.previous);
        },
        onSettled: () => (locationId ? invalidateLocationShifts(queryClient, locationId) : undefined),
    });

    /** Changes the shift's look. Ignored while another change is saved. */
    const update = (shiftId: number, patch: ShiftAppearancePatch) => {
        if (!locationId || mutation.isPending) return;
        mutation.mutate({ shiftId, patch });
    };

    return {
        update,
        savingId: mutation.isPending ? mutation.variables.shiftId : null,
    };
}
