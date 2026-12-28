// The "autoshift - Mish" browser extension (extension/ in the repo): in the user's own signed-in browser, it
// reads a week of Mishmarot's constraints page, and reads and fills its scheduling board. The only module
// that talks to `chrome`.

/** Set by `key` in extension/manifest.json; the Web Store will give its own (see extension/README.md). */
export const MISHMAROT_EXTENSION_ID = 'fnnpgnpmdoddlkhgkmfdkajbppinakll';
/** Where to install it from; null until it is in the Web Store. */
export const MISHMAROT_EXTENSION_URL: string | null = null;

// The extension gives up by itself after 75 seconds; this only covers one that never answers
const READ_TIMEOUT_MS = 90_000;
// The board is one page more (105 seconds), and filling it takes a moment per employee
const READ_BOARD_TIMEOUT_MS = 120_000;
const FILL_BOARD_TIMEOUT_MS = 240_000;
const PING_TIMEOUT_MS = 3_000;

// The failures the extension reports by the same code
const REPORTED_FAILURES = [
    'not_ready', 'no_department', 'unreadable_list', 'department_not_found', 'wrong_department', 'left_switched',
    'no_board', 'board_locked', 'unsupported_board', 'wrong_board', 'autosave_on', 'tab_closed', 'timeout',
] as const;
/** `outdated`: an installed version that doesn't know the message. */
export type ExtensionFailure = 'not_installed' | 'outdated' | 'failed' | typeof REPORTED_FAILURES[number];

/** A department of the user's Mishmarot; `id` is its number there. */
export interface MishmarotDepartment {
    id: string;
    name: string;
}

/** An employee group of a department; each has its own board. */
export type MishmarotGroup = MishmarotDepartment;

/** One cell of the board: a shift on a day. */
export interface MishmarotBoardDay {
    date: string; // 'YYYY-MM-DD'; a night belongs to the day it starts
    start: string;
    end: string;
    // The employee number in each place, or null for a free one
    places: (string | null)[];
}

/** A shift of the board. Two rows may have the same name and hours (e.g. two guards). */
export interface MishmarotBoardRow {
    shiftId: string;
    name: string;
    days: MishmarotBoardDay[];
}

export interface MishmarotBoard {
    groupId: string;
    // Mishmarot stores this board without the save button, so the extension won't fill it
    savesByItself: boolean;
    rows: MishmarotBoardRow[];
    // The employee numbers that can be placed on it
    employees: string[];
}

/** One employee to put in a free place. `knownShiftIds`: the rows AutoShift has them in that day. */
export interface MishmarotPlacement {
    shiftId: string;
    date: string;
    employeeId: string;
    knownShiftIds: string[];
}

/**
 * What came of a placement. `unknown`: the tab stopped answering, so only the board tells; the ones after it
 * are `not_tried`. The rest are explained in extension/board.js.
 */
export type MishmarotFillStatus =
    | 'added' | 'already' | 'busy' | 'taken' | 'missing' | 'refused' | 'unknown' | 'not_tried';
export interface MishmarotFillResult {
    status: MishmarotFillStatus;
    // What Mishmarot said while placing, also when it did place
    message?: string;
}

/** Why the extension gave no page. */
export class MishmarotExtensionError extends Error {
    readonly reason: ExtensionFailure;

    constructor(reason: ExtensionFailure) {
        super(`Mishmarot extension: ${reason}`);
        this.name = 'MishmarotExtensionError';
        this.reason = reason;
    }
}

type ExtensionMessage =
    | { type: 'ping' }
    | { type: 'list_departments' }
    | { type: 'read_week'; weekStart: string; departmentId?: string }
    | { type: 'read_board'; weekStart: string; departmentId?: string; groupId?: string }
    | { type: 'fill_board'; weekStart: string; departmentId?: string; groupId: string; placements: MishmarotPlacement[] };
type ExtensionAnswer =
    | {
        ok: true; version?: string; departments?: MishmarotDepartment[]; html?: string; switchedBack?: boolean;
        board?: MishmarotBoard; groups?: MishmarotGroup[]; results?: MishmarotFillResult[];
    }
    | { ok: false; code: string };

interface ChromeRuntime {
    sendMessage: (extensionId: string, message: ExtensionMessage, callback: (answer?: ExtensionAnswer) => void) => void;
    lastError?: { message?: string };
}

// Chrome exposes it to a page only when an installed extension lists the page's site
const chromeRuntime = (): ChromeRuntime | undefined =>
    (globalThis as { chrome?: { runtime?: ChromeRuntime } }).chrome?.runtime;

const send = (message: ExtensionMessage, timeoutMs: number): Promise<ExtensionAnswer> =>
    new Promise((resolve, reject) => {
        const runtime = chromeRuntime();
        if (!runtime?.sendMessage) {
            reject(new MishmarotExtensionError('not_installed'));
            return;
        }
        const timer = setTimeout(() => reject(new MishmarotExtensionError('timeout')), timeoutMs);
        runtime.sendMessage(MISHMAROT_EXTENSION_ID, message, (answer) => {
            clearTimeout(timer);
            // Reading lastError also keeps Chrome from logging it. No answer: removed or disabled
            if (runtime.lastError || !answer) reject(new MishmarotExtensionError('not_installed'));
            else resolve(answer);
        });
    });

/** Whether this browser can have the extension: Chrome, Edge and their relatives, on a computer. */
export const supportsExtension = (userAgent: string = navigator.userAgent): boolean =>
    /Chrome\//.test(userAgent) && !/Android|Mobile/.test(userAgent);

/** Whether the extension is installed, enabled and answering. */
export const isExtensionInstalled = async (): Promise<boolean> => {
    try {
        return (await send({ type: 'ping' }, PING_TIMEOUT_MS)).ok;
    } catch {
        return false;
    }
};

const failureOf = (answer: ExtensionAnswer): MishmarotExtensionError => {
    const code = answer.ok ? 'failed' : answer.code;
    if (code === 'bad_request') return new MishmarotExtensionError('outdated');
    return new MishmarotExtensionError(REPORTED_FAILURES.find(known => known === code) ?? 'failed');
};

/** The departments the user can connect to in Mishmarot. Throws a MishmarotExtensionError. */
export const listMishmarotDepartments = async (): Promise<MishmarotDepartment[]> => {
    const answer = await send({ type: 'list_departments' }, READ_TIMEOUT_MS);
    if (answer.ok && answer.departments) return answer.departments;
    throw failureOf(answer);
};

/**
 * The constraints page of the week that starts on `sunday` ('YYYY-MM-DD'), as HTML for the import, of the
 * given department or, with null, of the one connected in Mishmarot. `switchedBack` is false when
 * Mishmarot was left on this department instead of the one connected before.
 * Throws a MishmarotExtensionError.
 */
export const readMishmarotWeek = async (
    sunday: string,
    departmentId: string | null,
): Promise<{ html: string; switchedBack: boolean }> => {
    const answer = await send(
        { type: 'read_week', weekStart: sunday, ...(departmentId && { departmentId }) }, READ_TIMEOUT_MS,
    );
    if (answer.ok && answer.html) return { html: answer.html, switchedBack: answer.switchedBack !== false };
    throw failureOf(answer);
};

/**
 * The scheduling board of the week that starts on `sunday`, or `groups` when the department has several
 * employee groups and none was given. `departmentId` and `switchedBack` as in readMishmarotWeek.
 * Throws a MishmarotExtensionError.
 */
export const readMishmarotBoard = async (
    sunday: string,
    departmentId: string | null,
    groupId: string | null,
): Promise<{ board?: MishmarotBoard; groups?: MishmarotGroup[]; switchedBack: boolean }> => {
    const answer = await send({
        type: 'read_board', weekStart: sunday, ...(departmentId && { departmentId }), ...(groupId && { groupId }),
    }, READ_BOARD_TIMEOUT_MS);
    if (answer.ok && (answer.board || answer.groups)) {
        return { board: answer.board, groups: answer.groups, switchedBack: answer.switchedBack !== false };
    }
    throw failureOf(answer);
};

/**
 * Fills free places of the board and shows its tab, without saving: the user checks it and presses save in
 * Mishmarot, which stays connected to the department. One result per placement.
 * Throws a MishmarotExtensionError.
 */
export const fillMishmarotBoard = async (
    sunday: string,
    departmentId: string | null,
    groupId: string,
    placements: MishmarotPlacement[],
): Promise<MishmarotFillResult[]> => {
    const answer = await send({
        type: 'fill_board', weekStart: sunday, ...(departmentId && { departmentId }), groupId, placements,
    }, FILL_BOARD_TIMEOUT_MS);
    if (answer.ok && answer.results?.length === placements.length) return answer.results;
    throw failureOf(answer);
};
