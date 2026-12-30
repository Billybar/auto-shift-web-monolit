// src/features/schedule/hooks/useYalamExport.ts
import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { logError, toAppError } from '@/api/errors';
import { setLocationYalamUnit } from '@/api/locations';
import { allowedLocationsKey, yalamUnitsQuery } from '@/api/queries';
import {
    applyYalamExport, getYalamPostLinks, getYalamPosts, previewYalamExport, saveYalamPostLinks,
} from '@/api/yalamExport';
import { useAppLocation } from '@/context/useAppLocation';
import { isYalamCodeRequired } from '@/hooks/useYalamCode';
import { notify } from '@/lib/notify';
import { savedUnitOf, selectedUnitKeyOf, unitKey } from '@/lib/yalamUnits';
import type { YalamExportResult, YalamPost, YalamPostLink, YalamUnitOption } from '@/types';

export const yalamLinksKey = (locationId: number) => ['yalamExport', 'links', locationId] as const;
// Keyed by the Yalam unit too: a location may span several, and each has its own posts and week
const yalamPostsKey = (locationId: number, startOfWeek: string, unit: string) =>
    ['yalamExport', 'posts', locationId, startOfWeek, unit] as const;
const yalamPreviewsKey = (locationId: number, startOfWeek: string) => ['yalamExport', 'preview', locationId, startOfWeek] as const;
const yalamPreviewKey = (locationId: number, startOfWeek: string, unit: string) =>
    [...yalamPreviewsKey(locationId, startOfWeek), unit] as const;

// Every call reads Yalam and may sign in to it, which counts against the per-user limit: no automatic retry
// and no refetch on focus. A preview must show Yalam's state now, so it is never kept after the dialog.
const YALAM_CALL = { retry: false, refetchOnWindowFocus: false } as const;
const POSTS_FRESH_MS = 10 * 60_000;

/** One shift (and optionally one role) a post holds, as the editor shows it; '' = none picked. */
export interface LinkEntry {
    shiftId: number | '';
    positionId: number | '';
}

export type ExportStep = 'links' | 'preview';

const NO_LINKS: YalamPostLink[] = [];
const NO_POSTS: YalamPost[] = [];
const NO_UNITS: YalamUnitOption[] = [];

/**
 * The post's saved links, else one entry: the suggested shift while no post of the unit has a link
 * (`suggest`). Once one has, a post without one was left out ("לא לייצא", which saves no row), so a
 * suggestion would undo that choice, and the next save would link the post again. Links of the
 * location's other Yalam units don't count.
 */
const savedEntriesOf = (post: YalamPost, links: YalamPostLink[], suggest: boolean): LinkEntry[] => {
    const saved = links.filter(link => link.yalam_site_id === post.site_id);
    return saved.length > 0
        ? saved.map(link => ({ shiftId: link.shift_id, positionId: link.position_id ?? '' }))
        : [{ shiftId: suggest ? post.suggested_shift_id ?? '' : '', positionId: '' }];
};

/** An apply that needs no explanation: nothing failed, nothing was saved with a warning or found absent. */
export const isCleanExport = (result: YalamExportResult): boolean =>
    result.failed.length === 0 && result.warnings.length === 0 && result.skipped.every(item => item.reason !== 'absent');

/**
 * The export of a week's saved schedule to Yalam, to the Yalam unit picked first. The unit is saved on
 * the location and shared with the constraints sync; a location that spans several units exports to
 * each in turn. Then two steps:
 * 1. links: which of the location's shifts each Yalam post holds. Shown first while none of the unit's
 *    posts has one, or when the user asks to edit them. The posts come from Yalam's week.
 * 2. preview: what the export would add and change, then apply.
 * Once Yalam ends the server's session, any of the Yalam calls may need a new SMS code (`needsCode`).
 * Mount it once per opening of the dialog: it starts from the saved links.
 */
export function useYalamExport(locationId: number, startOfWeek: string) {
    const queryClient = useQueryClient();
    const { availableLocations } = useAppLocation();

    // --- The Yalam unit ---
    // Listed before any other Yalam call, so the dialog signs in once (the server reuses the session)
    const unitsQuery = useQuery(yalamUnitsQuery());
    const units = unitsQuery.data ?? NO_UNITS;
    const savedUnit = savedUnitOf(availableLocations.find(loc => loc.id === locationId));
    const savedKey = savedUnit ? unitKey(savedUnit) : '';
    const [chosenUnitKey, setChosenUnitKey] = useState('');
    const selectedUnitKey = selectedUnitKeyOf(chosenUnitKey, savedKey, units);
    const unitReady = unitsQuery.isSuccess && selectedUnitKey !== '';
    // The unit this dialog last saved on the location ('' after a failed save: unknown), ahead of the
    // location list, which is read again after each save
    const savedHere = useRef<string | null>(null);

    /**
     * Saves the picked unit on the location before a call that reads it from there. Inside the posts and
     * preview fetchers, whose keys hold the unit: a new pick fetches them again, and saves it first.
     */
    const withUnit = async <T>(unit: string, read: () => Promise<T>): Promise<T> => {
        const option = units.find(u => unitKey(u) === unit);
        if (option && unit !== (savedHere.current ?? savedKey)) {
            savedHere.current = unit;
            try {
                await setLocationYalamUnit(locationId, option);
            } catch (error) {
                savedHere.current = '';
                throw error;
            }
            void queryClient.invalidateQueries({ queryKey: allowedLocationsKey });
        }
        return read();
    };

    // --- The links ---
    const linksQuery = useQuery({ queryKey: yalamLinksKey(locationId), queryFn: () => getYalamPostLinks(locationId) });
    const links = linksQuery.data ?? NO_LINKS;
    // null: decided by the saved links (none of the unit's posts linked → the links step)
    const [chosenStep, setChosenStep] = useState<ExportStep | null>(null);

    const previewQuery = useQuery({
        queryKey: yalamPreviewKey(locationId, startOfWeek, selectedUnitKey),
        queryFn: () => withUnit(selectedUnitKey, () => previewYalamExport(locationId, startOfWeek)),
        enabled: unitReady && linksQuery.isSuccess && links.length > 0 && chosenStep !== 'links',
        // Read again only when it can have changed: the links were saved (dropped then), after an export
        // (backToPreview) or on retry. Gone with the dialog, so the next opening reads Yalam's state now.
        staleTime: Infinity,
        gcTime: 0,
        ...YALAM_CALL,
    });
    const linkedPosts = previewQuery.data?.linked_posts;
    const step: ExportStep | null = !linksQuery.isSuccess ? null
        : chosenStep ?? (links.length === 0 || linkedPosts === 0 ? 'links' : 'preview');

    const postsQuery = useQuery({
        queryKey: yalamPostsKey(locationId, startOfWeek, selectedUnitKey),
        queryFn: () => withUnit(selectedUnitKey, () => getYalamPosts(locationId, startOfWeek)),
        enabled: unitReady && step === 'links',
        staleTime: POSTS_FRESH_MS,
        ...YALAM_CALL,
    });
    const posts = postsQuery.data ?? NO_POSTS;
    // Whether any post of the unit has a saved link (the others may be of the location's other units)
    const hasUnitLinks = posts.some(post => links.some(link => link.yalam_site_id === post.site_id));
    // The user's changes, by post; a post with none shows its saved links
    const [edits, setEdits] = useState<Record<number, LinkEntry[]>>({});
    const entriesOf = (post: YalamPost): LinkEntry[] => edits[post.site_id] ?? savedEntriesOf(post, links, !hasUnitLinks);
    const setEntries = (post: YalamPost, entries: LinkEntry[]) => setEdits(prev => ({ ...prev, [post.site_id]: entries }));

    const setEntry = (post: YalamPost, index: number, change: Partial<LinkEntry>) =>
        setEntries(post, entriesOf(post).map((entry, i) => {
            if (i !== index) return entry;
            const next = { ...entry, ...change };
            // A role only means something with a shift
            return next.shiftId === '' ? { shiftId: '', positionId: '' } : next;
        }));
    const addEntry = (post: YalamPost) => setEntries(post, [...entriesOf(post), { shiftId: '', positionId: '' }]);
    const removeEntry = (post: YalamPost, index: number) => setEntries(post, entriesOf(post).filter((_, i) => i !== index));

    /** The links the editor shows, plus saved ones of posts Yalam doesn't list this week (kept as they are). */
    const desiredLinks = (): YalamPostLink[] => {
        const listed = new Set(posts.map(post => post.site_id));
        const kept = links.filter(link => !listed.has(link.yalam_site_id));
        const edited = posts.flatMap(post => entriesOf(post)
            .filter((entry): entry is { shiftId: number; positionId: number | '' } => entry.shiftId !== '')
            .map(entry => ({
                yalam_site_id: post.site_id,
                yalam_site_name: post.name,
                shift_id: entry.shiftId,
                position_id: entry.positionId === '' ? null : entry.positionId,
            })));
        return [...kept, ...edited];
    };

    const saveLinksMutation = useMutation({
        mutationFn: (desired: YalamPostLink[]) => saveYalamPostLinks(locationId, desired),
        onSuccess: (saved) => {
            queryClient.setQueryData(yalamLinksKey(locationId), saved);
            setEdits({});
            // The preview depends on the links
            queryClient.removeQueries({ queryKey: yalamPreviewsKey(locationId, startOfWeek) });
            setChosenStep('preview');
        },
        onError: (error) => logError('Failed to save the Yalam post links:', error),
    });

    // --- The export ---
    const applyMutation = useMutation({
        mutationFn: () => applyYalamExport(locationId, startOfWeek),
        // The preview it ran from is out of date now. It isn't dropped here: the query is still mounted, so
        // that would read Yalam again behind the result. backToPreview reads it again.
        onSuccess: (result) => {
            if (isCleanExport(result)) {
                notify.success(
                    'הסידור יוצא ל-Yalam',
                    `נוספו: ${result.added.length} · עודכנו: ${result.updated.length}. הסידור ב-Yalam עדיין לא פורסם.`,
                );
            }
        },
        onError: (error) => logError('Failed to export the schedule to Yalam:', error),
    });

    /** Saves the links and moves on to the preview. */
    const saveLinks = async (): Promise<void> => {
        try {
            await saveLinksMutation.mutateAsync(desiredLinks());
        } catch {
            // Shown as `saveLinksError`
        }
    };

    /** Runs the export. Returns true for a clean one, so the dialog can close. */
    const apply = async (): Promise<boolean> => {
        try {
            return isCleanExport(await applyMutation.mutateAsync());
        } catch {
            return false;
        }
    };

    /** Picks the Yalam unit to export to. Saved on the location by the next posts or preview call. */
    const chooseUnit = (key: string) => {
        if (key === selectedUnitKey) return;
        applyMutation.reset();
        saveLinksMutation.reset();
        setEdits({});
        setChosenStep(null);
        setChosenUnitKey(key);
    };

    const editLinks = () => {
        saveLinksMutation.reset();
        setEdits({});
        setChosenStep('links');
    };

    /** Back to the preview: from the links editor, or after an export, to read Yalam again. */
    const backToPreview = () => {
        applyMutation.reset();
        setEdits({});
        if (step === 'preview') void previewQuery.refetch();
        setChosenStep('preview');
    };

    const yalamQueries = [unitsQuery, previewQuery, postsQuery];
    const needsCode = isYalamCodeRequired(applyMutation.error)
        || yalamQueries.some(query => !query.isFetching && isYalamCodeRequired(query.error));

    /** Signed in to Yalam again: read what failed. An export that was refused is never sent again by itself. */
    const handleSignedIn = () => {
        applyMutation.reset();
        for (const query of yalamQueries) {
            if (isYalamCodeRequired(query.error)) void query.refetch();
        }
    };

    const errorOf = (error: unknown) => (error ? toAppError(error) : null);

    return {
        step,
        // A new sign-in to Yalam with an SMS code comes before anything else
        needsCode,
        handleSignedIn,
        // The Yalam unit
        units,
        isLoadingUnits: unitsQuery.isLoading,
        unitsLoadError: unitsQuery.isError ? toAppError(unitsQuery.error) : null,
        reloadUnits: () => void unitsQuery.refetch(),
        selectedUnitKey,
        chooseUnit,
        // A Yalam read is under way (for the picked unit, which it saved first)
        isReadingYalam: postsQuery.isFetching || previewQuery.isFetching,
        // The saved links
        isLoadingLinks: linksQuery.isLoading,
        linksLoadError: linksQuery.isError ? toAppError(linksQuery.error) : null,
        reloadLinks: () => void linksQuery.refetch(),
        hasUnitLinks,
        // The links editor
        posts,
        isLoadingPosts: postsQuery.isFetching && !postsQuery.data,
        postsLoadError: postsQuery.isError ? toAppError(postsQuery.error) : null,
        reloadPosts: () => void postsQuery.refetch(),
        entriesOf,
        setEntry,
        addEntry,
        removeEntry,
        saveLinks,
        isSavingLinks: saveLinksMutation.isPending,
        saveLinksError: errorOf(saveLinksMutation.error),
        editLinks,
        // The preview and the export
        preview: previewQuery.data ?? null,
        isLoadingPreview: previewQuery.isFetching,
        previewError: previewQuery.isError && !previewQuery.isFetching ? toAppError(previewQuery.error) : null,
        reloadPreview: () => void previewQuery.refetch(),
        apply,
        isApplying: applyMutation.isPending,
        applyError: errorOf(applyMutation.error),
        // An export that ran, but needs explaining (failures, warnings, absences)
        result: applyMutation.data && !isCleanExport(applyMutation.data) ? applyMutation.data : null,
        backToPreview,
    };
}

export type YalamExport = ReturnType<typeof useYalamExport>;
