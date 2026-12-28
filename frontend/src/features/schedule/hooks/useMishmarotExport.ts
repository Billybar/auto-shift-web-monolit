// src/features/schedule/hooks/useMishmarotExport.ts
import { useMemo, useState } from 'react';
import { useMutation } from '@tanstack/react-query';

import { logError } from '@/api/errors';
import { mishmarotMessageOf, useMishmarotDepartments } from '@/hooks/useMishmarotDepartments';
import { readStored, store } from '@/lib/browserStorage';
import {
    type PlannedPlacement, type RowLinks, planMishmarotExport, resolveRowLinks, rowChoices, workedRoles,
} from '@/lib/mishmarotExport';
import { type MishmarotFillResult, fillMishmarotBoard, readMishmarotBoard } from '@/lib/mishmarotExtension';
import { notify } from '@/lib/notify';
import type { Assignment, Employee, ShiftDefinition } from '@/types';

export interface MishmarotExportInput {
    locationId: number;
    // The week's Sunday, 'YYYY-MM-DD'
    weekStart: string;
    shifts: ShiftDefinition[];
    employees: Employee[];
    // The saved ones
    assignments: Assignment[];
}

export type FilledPlacement = PlannedPlacement & MishmarotFillResult;

// A department has its own board, so its own choice of rows
const linksKey = (locationId: number, departmentId: string) => `mishmarotRows:${locationId}:${departmentId}`;

const storedLinks = (key: string): RowLinks => {
    try {
        const saved: unknown = JSON.parse(readStored(key) ?? '{}');
        if (!saved || typeof saved !== 'object') return {};
        return Object.fromEntries(Object.entries(saved).filter(([, rows]) => Array.isArray(rows))) as RowLinks;
    } catch {
        return {};
    }
};

/**
 * The export of a week's saved schedule to Mishmarot's board, through the browser extension:
 * 1. start: the department (shared with the constraints sync), then the extension reads the board. A
 *    department with several employee groups asks which one.
 * 2. links: the board rows that take each shift and role. Only when the hours don't settle it, or on
 *    request. Kept in this browser.
 * 3. preview: what would be added, then the extension fills the free places and shows the tab.
 * 4. result: nothing is saved until the user presses save in Mishmarot.
 * Mount it once per opening of the dialog.
 */
export function useMishmarotExport({ locationId, weekStart, shifts, employees, assignments }: MishmarotExportInput) {
    const mishmarot = useMishmarotDepartments(locationId, true);
    const { departmentId } = mishmarot;
    const storageKey = linksKey(locationId, departmentId);
    const [links, setLinks] = useState<RowLinks>(() => storedLinks(storageKey));
    // The rows being picked, while the links step was asked for or is needed
    const [draftLinks, setDraftLinks] = useState<RowLinks | null>(null);

    const fillMutation = useMutation({
        mutationFn: async ({ groupId, toAdd }: { groupId: string; toAdd: PlannedPlacement[] }): Promise<FilledPlacement[]> => {
            const results = await fillMishmarotBoard(
                weekStart, departmentId || null, groupId, toAdd.map(item => item.placement),
            );
            return toAdd.map((item, index) => ({ ...item, ...results[index] }));
        },
        onError: (error) => logError('Failed to fill the Mishmarot board:', error),
    });

    const readMutation = useMutation({
        mutationFn: (groupId: string | null) => readMishmarotBoard(weekStart, departmentId || null, groupId),
        onMutate: () => {
            fillMutation.reset();
            setDraftLinks(null);
            setLinks(storedLinks(storageKey));
        },
        onSuccess: ({ switchedBack }) => {
            if (!switchedBack) {
                notify.warning(
                    'Mishmarot נשאר מחובר למחלקה של הייצוא',
                    'לפני שממשיכים לעבוד ב-Mishmarot, יש להתחבר שוב למחלקה הקודמת.',
                );
            }
        },
        onError: (error) => logError('Failed to read the Mishmarot board:', error),
    });

    const board = readMutation.data?.board ?? null;
    const roles = useMemo(() => workedRoles(assignments, shifts), [assignments, shifts]);
    const resolved = useMemo(() => board && resolveRowLinks(roles, board, links), [board, roles, links]);
    const plan = useMemo(
        () => board && resolved && planMishmarotExport(assignments, employees, shifts, board, resolved.links),
        [assignments, employees, shifts, board, resolved],
    );
    const pickedLinks = draftLinks ?? resolved?.links ?? {};

    const step = fillMutation.data ? 'result' as const
        : !board || !resolved ? 'start' as const
            : draftLinks || resolved.needsChoice ? 'links' as const : 'preview' as const;

    return {
        mishmarot: {
            ...mishmarot,
            chooseDepartment: (id: string) => {
                // What was read is another department's board
                readMutation.reset();
                fillMutation.reset();
                setDraftLinks(null);
                mishmarot.chooseDepartment(id);
            },
        },
        step,

        // --- start ---
        read: () => readMutation.mutate(null),
        readGroup: (groupId: string) => readMutation.mutate(groupId),
        /** Reads the same board again. */
        readAgain: () => readMutation.mutate(board?.groupId ?? null),
        isReading: readMutation.isPending,
        readError: readMutation.error ? mishmarotMessageOf(readMutation.error) : null,
        groups: readMutation.data?.groups ?? null,

        // --- links ---
        roles,
        choices: useMemo(() => (board ? rowChoices(board) : []), [board]),
        pickedLinks,
        toggleRows: (key: string, shiftIds: string[]) => {
            const picked = pickedLinks[key] ?? [];
            const isOn = shiftIds.some(id => picked.includes(id));
            setDraftLinks({
                ...pickedLinks,
                [key]: isOn ? picked.filter(id => !shiftIds.includes(id)) : [...picked, ...shiftIds],
            });
        },
        editLinks: () => setDraftLinks(pickedLinks),
        // Without a choice there is no preview to go back to
        cancelLinks: resolved?.needsChoice ? null : () => setDraftLinks(null),
        saveLinks: () => {
            // Those of roles nobody works this week stay
            const next = { ...links, ...pickedLinks };
            store(storageKey, JSON.stringify(next));
            setLinks(next);
            setDraftLinks(null);
        },

        // --- preview and result ---
        plan,
        savesByItself: !!board?.savesByItself,
        fill: () => {
            if (board && plan) fillMutation.mutate({ groupId: board.groupId, toAdd: plan.toAdd });
        },
        isFilling: fillMutation.isPending,
        fillError: fillMutation.error ? mishmarotMessageOf(fillMutation.error) : null,
        filled: fillMutation.data ?? null,
    };
}

export type MishmarotExport = ReturnType<typeof useMishmarotExport>;
