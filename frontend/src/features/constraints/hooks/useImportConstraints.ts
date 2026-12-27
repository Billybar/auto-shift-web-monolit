// src/features/constraints/hooks/useImportConstraints.ts
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { importConstraintsFromHtml } from '@/api/constraints';
import { logError, toAppError } from '@/api/errors';
import { upcomingSunday } from '@/lib/dates';
import { notify } from '@/lib/notify';
import type { ImportConstraintsResult, ImportSource } from '@/types';
import { invalidateConstraintViews } from './constraintCaches';

/** The systems a constraints export can come from; ids match the backend ConstraintSource enum. */
export const IMPORT_SOURCES: { id: ImportSource; name: string }[] = [
    { id: 'yalam', name: 'Yalam' },
    { id: 'mishmarot', name: 'Mishmarot' },
];

/** The source choice that lets the backend detect the system from the file. */
export const AUTO_SOURCE = '';
export type SourceChoice = ImportSource | typeof AUTO_SOURCE;

/** The display name of a source. */
export const sourceName = (source: ImportSource): string =>
    IMPORT_SOURCES.find(src => src.id === source)?.name ?? source;

/** Why a file can't be imported, or null for an HTML export. */
export const htmlFileError = (file: File): string | null => {
    const name = file.name.toLowerCase();
    return name.endsWith('.html') || name.endsWith('.htm') ? null : 'יש לבחור קובץ HTML (סיומת ‎.html או ‎.htm).';
};

// Nothing the user must read: every employee in the file (or the sync) was found and updated,
// each of them had at least one constraint, and every mark was understood
export const isCleanImport = (result: ImportConstraintsResult): boolean =>
    result.processed_employees_count > 0
    && result.missing_employees.length === 0
    && result.no_constraints_employees.length === 0
    && result.unrecognized_cells === 0;

interface ImportRequest {
    file: File;
    source: SourceChoice;
    weekStart: string;
}

/**
 * The constraints import form: an HTML export from an external system, its source (detected from the
 * file by default), and the week it covers (the upcoming Sunday by default). A clean import shows a toast; one that needs explaining
 * (unlinked employees, employees without constraints, or nobody found) is kept as `result`. Any import that updated employees
 * refreshes every cached view of constraints. Mount it once per opening, since it starts empty.
 */
export function useImportConstraints(locationId: number) {
    const queryClient = useQueryClient();
    const [file, setFile] = useState<File | null>(null);
    const [source, setSource] = useState<SourceChoice>(AUTO_SOURCE);
    const [weekStart, setWeekStart] = useState<string>(() => upcomingSunday());
    // A check that failed before sending
    const [validationError, setValidationError] = useState<string | null>(null);

    const mutation = useMutation({
        mutationFn: (request: ImportRequest) =>
            importConstraintsFromHtml(request.file, request.source || null, request.weekStart, locationId),
        onSuccess: (result) => {
            if (isCleanImport(result)) {
                const notesPart = result.imported_notes_count > 0 ? ` ו-${result.imported_notes_count} הערות` : '';
                notify.success(`האילוצים יובאו מ-${sourceName(result.source)}`, `עודכנו אילוצים עבור ${result.processed_employees_count} עובדים${notesPart}.`);
            }
            if (result.processed_employees_count > 0) return invalidateConstraintViews(queryClient);
        },
        onError: (error) => logError('Failed to import constraints:', error),
    });

    /** Takes the picked file, or refuses one that isn't an HTML export. */
    const chooseFile = (picked: File) => {
        const fileError = htmlFileError(picked);
        mutation.reset();
        setValidationError(fileError);
        setFile(fileError ? null : picked);
    };

    /** Runs the import. Returns true for a clean import, so the modal can close. */
    const submit = async (): Promise<boolean> => {
        const missing = !file ? 'יש לבחור קובץ HTML לייבוא.' : !weekStart ? 'יש לבחור את תאריך תחילת השבוע.' : null;
        if (missing || !file) {
            mutation.reset();
            setValidationError(missing);
            return false;
        }
        setValidationError(null);
        try {
            return isCleanImport(await mutation.mutateAsync({ file, source, weekStart }));
        } catch {
            return false;
        }
    };

    const result = mutation.data && !isCleanImport(mutation.data) ? mutation.data : null;
    // The reason comes from the backend error code when there is one (e.g. no shifts defined)
    const error = validationError ?? (mutation.error ? toAppError(mutation.error).message : null);

    return {
        file,
        source,
        setSource,
        weekStart,
        setWeekStart,
        chooseFile,
        submit,
        error,
        result,
        isPending: mutation.isPending,
    };
}
