// src/hooks/useMishmarotDepartments.ts
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';

import { toAppError } from '@/api/errors';
import {
    type ExtensionFailure, type MishmarotDepartment, MishmarotExtensionError, isExtensionInstalled,
    listMishmarotDepartments, supportsExtension,
} from '@/lib/mishmarotExtension';
import { readStored, store } from '@/lib/browserStorage';

const EXTENSION_MESSAGES: Record<ExtensionFailure, string> = {
    not_installed: 'התוסף לא מגיב. ודא שהוא מותקן ופעיל, רענן את הדף ונסה שוב.',
    not_ready: 'הדף לא נפתח ב-Mishmarot. בלשונית שנפתחה, ודא שאתה מחובר ל-Mishmarot ולמחלקה, ואז חזור לכאן ונסה שוב.',
    no_department: 'לא נבחרה מחלקה ב-Mishmarot. בלשונית שנפתחה, לחץ "התחבר" ליד המחלקה הרצויה, ואז חזור לכאן ונסה שוב.',
    outdated: 'גרסת התוסף ישנה. רענן את התוסף בדף התוספים של הדפדפן, רענן את הדף הזה ונסה שוב.',
    unreadable_list: 'דף המחלקות נפתח ב-Mishmarot, אבל לא זוהתה בו רשימת מחלקות.',
    department_not_found: 'המחלקה שנבחרה לא נמצאת ברשימת המחלקות שלך ב-Mishmarot. רענן את הרשימה ובחר שוב.',
    wrong_department: 'Mishmarot הציג מחלקה אחרת מזו שנבחרה, ולכן הפעולה הופסקה. נסה שוב.',
    left_switched: 'הפעולה הופסקה, וייתכן ש-Mishmarot נשאר מחובר למחלקה אחרת. התחבר שוב למחלקה שלך לפני שתמשיך לעבוד שם.',
    no_board: 'הסידור של השבוע הזה לא נפתח ב-Mishmarot. פתח אותו שם פעם אחת, ודא שאפשר לערוך אותו, ואז נסה שוב.',
    board_locked: 'מישהו אחר עורך עכשיו את הסידור ב-Mishmarot. נסה שוב כשהעריכה תסתיים.',
    unsupported_board: 'המחלקה עובדת ב-Mishmarot עם מסך סידור מסוג אחר, שהייצוא עדיין לא תומך בו.',
    wrong_board: 'Mishmarot פתח סידור של שבוע אחר, ולכן הפעולה הופסקה. ודא שהשבוע קיים ב-Mishmarot ונסה שוב.',
    autosave_on: 'ב-Mishmarot פועלת שמירה אוטומטית, ולכן לא מולא דבר: השינויים היו נשמרים לפני שבדקת אותם. כבה אותה ונסה שוב.',
    tab_closed: 'הלשונית של Mishmarot נסגרה לפני שהקריאה הסתיימה. נסה שוב, והשאר אותה פתוחה עד שתיסגר מעצמה.',
    timeout: 'Mishmarot לא הגיב בזמן. נסה שוב.',
    failed: 'לא ניתן היה לקרוא את הנתונים מ-Mishmarot. נסה שוב.',
};

/** Hebrew for a failed call to the extension, or to the server after it. */
export const mishmarotMessageOf = (error: unknown): string =>
    error instanceof MishmarotExtensionError ? EXTENSION_MESSAGES[error.reason] : toAppError(error).message;

// Loading the departments closes its tab, so there is no tab to send the user to
const listMessageOf = (error: unknown): string =>
    error instanceof MishmarotExtensionError && error.reason === 'not_ready'
        ? 'רשימת המחלקות לא נפתחה ב-Mishmarot. ודא שאתה מחובר ל-Mishmarot בדפדפן הזה ונסה שוב.'
        : mishmarotMessageOf(error);

// The departments and each location's choice are kept in this browser, beside the Mishmarot sign-in they
// belong to, so the list is read only once
const DEPARTMENTS_KEY = 'mishmarotDepartments';
const choiceKey = (locationId: number) => `mishmarotDepartment:${locationId}`;

const storedDepartments = (): MishmarotDepartment[] | undefined => {
    try {
        const saved: unknown = JSON.parse(readStored(DEPARTMENTS_KEY) ?? 'null');
        return Array.isArray(saved) && saved.length > 0 ? saved as MishmarotDepartment[] : undefined;
    } catch {
        return undefined;
    }
};

const NO_DEPARTMENTS: MishmarotDepartment[] = [];

/**
 * The browser extension and the Mishmarot department of a location, shared by the constraints sync and the
 * schedule export. While `active` is false it doesn't look for the extension. When the departments can't be
 * listed (e.g. a user with a single one), `departmentId` stays '' and the department connected in Mishmarot is used.
 */
export function useMishmarotDepartments(locationId: number, active: boolean) {
    const isSupported = supportsExtension();

    const extensionQuery = useQuery({
        queryKey: ['mishmarotExtension'],
        queryFn: isExtensionInstalled,
        enabled: active && isSupported,
        // It may have been installed since the last look
        staleTime: 0,
        gcTime: 0,
    });

    const departmentsQuery = useQuery({
        queryKey: ['mishmarotDepartments'],
        queryFn: async () => {
            const listed = await listMishmarotDepartments();
            store(DEPARTMENTS_KEY, JSON.stringify(listed));
            return listed;
        },
        initialData: storedDepartments,
        // After a failure only the user starts it again ("נסה שוב"), not reopening the modal or its tab
        enabled: (query) => active && extensionQuery.data === true && query.state.status !== 'error',
        // Reading it opens a tab, so only once, or when the user asks
        staleTime: Infinity,
        retry: false,
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
    });
    const departments = departmentsQuery.data ?? NO_DEPARTMENTS;
    const [chosenDepartment, setChosenDepartment] = useState(() => readStored(choiceKey(locationId)) ?? '');
    const departmentId = departments.find(({ id }) => id === chosenDepartment)?.id
        ?? (departments.length === 1 ? departments[0].id : '');

    const chooseDepartment = (id: string) => {
        setChosenDepartment(id);
        store(choiceKey(locationId), id);
    };

    return {
        isSupported,
        isChecking: extensionQuery.isLoading,
        isInstalled: extensionQuery.data === true,
        checkAgain: () => void extensionQuery.refetch(),
        departments,
        departmentId,
        // There is a list, and nothing chosen from it yet
        needsDepartment: departments.length > 0 && !departmentId,
        chooseDepartment,
        isLoadingDepartments: departmentsQuery.isFetching,
        departmentsError: departmentsQuery.error ? listMessageOf(departmentsQuery.error) : null,
        reloadDepartments: () => void departmentsQuery.refetch(),
    };
}

export type MishmarotDepartments = ReturnType<typeof useMishmarotDepartments>;
