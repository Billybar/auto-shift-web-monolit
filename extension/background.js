import { fillPlace, findBoard, readBoard } from './board.js';
import { readConstraintsPage, useDepartmentsPage } from './page.js';

/**
 * The messages the AutoShift page can send (frontend/src/lib/mishmarotExtension.ts):
 *   { type: 'ping' }             → { ok: true, version }
 *   { type: 'list_departments' } → { ok: true, departments: [{ id, name }] }
 *   { type: 'read_week', weekStart: 'YYYY-MM-DD', departmentId? } → { ok: true, html, switchedBack }
 *     Connects to the department first when another one is connected, and back to that one at the end
 *     (`switchedBack` is false when that failed). Without `departmentId` it reads the connected one.
 *   { type: 'read_board', weekStart, departmentId?, groupId? } → { ok: true, board, switchedBack }, or
 *     { ok: true, groups: [{ id, name }], switchedBack } when the department has several employee groups and
 *     none was given. `board` is what readBoard() in board.js returns for the week, with its `groupId`.
 *   { type: 'fill_board', weekStart, departmentId?, groupId, placements: [{ shiftId, date, employeeId, knownShiftIds }] }
 *     → { ok: true, results: [{ status, message? }] }, one per placement: a status of fillPlace() in board.js,
 *     'unknown' (the tab didn't answer, so look at the board) or 'not_tried' (after an 'unknown').
 *     Fills only places that are free now, then shows the tab. It never saves: the user checks the board and
 *     presses save there, so Mishmarot stays connected to this department.
 * A failure is { ok: false, code }: 'forbidden', 'bad_request', 'not_ready' (the page isn't there: signed
 * out, or a bot check), 'no_department' (signed in to the management level, with no department connected),
 * 'unreadable_list' (the departments page opened, but no list was recognized on it),
 * 'department_not_found' (not in the user's list), 'wrong_department' (Mishmarot showed another one),
 * 'left_switched' (failed after connecting to the chosen department, and couldn't connect back),
 * 'no_board' (the board didn't open for this week), 'board_locked' (somebody else is editing it),
 * 'unsupported_board' (the department works with another kind of board), 'wrong_board' (the board that opened is
 * of another week), 'autosave_on' (Mishmarot would store the changes by itself, so nothing was filled),
 * 'tab_closed' (the tab went away before the reading ended), 'timeout' or 'failed'.
 */

const ALLOWED_ORIGINS = ['https://autoshift.co.il', 'https://www.autoshift.co.il'];
const LOCAL_ORIGIN = /^http:\/\/localhost(:\d+)?$/;

// For the whole reading, through all its pages
const READ_TIMEOUT_MS = 60_000;
// The board is one more page, and a heavy one
const BOARD_TIMEOUT_MS = 90_000;
const SWITCH_BACK_TIMEOUT_MS = 15_000;
const LIST_TIMEOUT_MS = 20_000;
// A script the tab doesn't answer (e.g. the page shows a dialog)
const SCRIPT_TIMEOUT_MS = 3_000;
// Two questions to Mishmarot's server, or the page's rule checks after a placement
const SLOW_SCRIPT_TIMEOUT_MS = 10_000;
// How long a loaded page may lack the table before we give up: a bot check reloads the page by itself
const TABLE_WAIT_MS = 6_000;
const POLL_MS = 400;

// Mishmarot redirects the constraints page here while no department is connected
const MANAGEMENT_HOME = /^https:\/\/s3\.mishmarot\.co\.il\/a_index123\.asp/i;
const DEPARTMENTS_URL = 'https://s3.mishmarot.co.il/a_dep.asp';
const DEPARTMENTS_PAGE = /^https:\/\/s3\.mishmarot\.co\.il\/a_dep\.asp/i;

// The board with a row per shift. Another department may work with a different kind
const SHIFT_BOARD = /^\/?light_m_shibutznew\.asp$/i;
const BOARD_PAGE = /^https:\/\/s3\.mishmarot\.co\.il\/light_m_shibutznew\.asp/i;
// The read-only schedule, where Mishmarot sends whoever opens a board that somebody else is editing
const LOCKED_BOARD = /^https:\/\/s3\.mishmarot\.co\.il\/sidurAvoda2\.asp/i;
const MAX_PLACEMENTS = 500;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export const isAllowedOrigin = (origin) => ALLOWED_ORIGINS.includes(origin) || LOCAL_ORIGIN.test(origin ?? '');

/** A real 'YYYY-MM-DD' date as a UTC Date, or null. */
function parseDate(text) {
    if (typeof text !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(text)) return null;
    const date = new Date(`${text}T00:00:00Z`);
    return Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== text ? null : date;
}

/** A week's Sunday as Mishmarot's addresses write it ('M/D/YYYY'), or null when it isn't a real Sunday. */
function shownSunday(weekStart) {
    const date = parseDate(weekStart);
    return date?.getUTCDay() === 0 ? `${date.getUTCMonth() + 1}/${date.getUTCDate()}/${date.getUTCFullYear()}` : null;
}

/** The constraints page of a week, or null when `weekStart` isn't a real 'YYYY-MM-DD' Sunday. */
export function weekUrl(weekStart) {
    const shown = shownSunday(weekStart);
    return shown && `https://s3.mishmarot.co.il/m_change.asp?bla=bla&sederBy=hagashot&ss=${shown}`;
}

/** The week's seven dates, 'YYYY-MM-DD'. */
const datesOf = (weekStart) => Array.from({ length: 7 }, (_, day) => {
    const date = parseDate(weekStart);
    date.setUTCDate(date.getUTCDate() + day);
    return date.toISOString().slice(0, 10);
});

/** Ends the reading with a failure code. */
class ReadError extends Error {
    constructor(code) {
        super(code);
        this.code = code;
    }
}

/** Runs a function of page.js or board.js in the tab, or null while it can't (still navigating, or another site). */
async function runInTab(tabId, func, args = [], world = 'ISOLATED', timeoutMs = SCRIPT_TIMEOUT_MS) {
    try {
        const injections = await Promise.race([
            chrome.scripting.executeScript({ target: { tabId }, func, args, world }),
            sleep(timeoutMs),
        ]);
        return injections?.[0]?.result ?? null;
    } catch {
        return null;
    }
}

/**
 * Polls the tab until `check(tab)` gives a value. Throws a ReadError when it never does. It also checks
 * while the page loads: what we need may be there long before its last image or script.
 */
async function waitForTab(tabId, deadline, check) {
    let loadedSince = null;
    while (Date.now() < deadline) {
        await sleep(POLL_MS);
        let tab;
        try {
            tab = await chrome.tabs.get(tabId);
        } catch {
            throw new ReadError('tab_closed');
        }
        const value = await check(tab);
        if (value) return value;
        if (tab.status !== 'complete') {
            loadedSince = null;
            continue;
        }
        loadedSince ??= Date.now();
        if (Date.now() - loadedSince >= TABLE_WAIT_MS) throw new ReadError('not_ready');
    }
    throw new ReadError('timeout');
}

const waitForWeek = (tabId, deadline) => waitForTab(tabId, deadline, async (tab) => {
    if (MANAGEMENT_HOME.test(tab.url ?? '')) throw new ReadError('no_department');
    const page = await runInTab(tabId, readConstraintsPage);
    return page?.found ? page : null;
});

function waitForDepartments(tabId, deadline) {
    let reopened = false;
    return waitForTab(tabId, deadline, async (tab) => {
        // Mishmarot sometimes answers with the management home instead of the list. Asked once more, it opens
        if (!reopened && tab.status === 'complete' && MANAGEMENT_HOME.test(tab.url ?? '')) {
            reopened = true;
            await chrome.tabs.update(tabId, { url: DEPARTMENTS_URL });
            return null;
        }
        const departments = await runInTab(tabId, useDepartmentsPage, [null]);
        return departments?.length ? departments : null;
    });
}

/** Connects the user's Mishmarot session to a department, by pressing its button in the list. */
async function connectDepartment(tabId, departmentId, deadline) {
    await chrome.tabs.update(tabId, { url: DEPARTMENTS_URL });
    const departments = await waitForDepartments(tabId, deadline);
    if (!departments.some(({ id }) => id === departmentId)) throw new ReadError('department_not_found');
    // The page's own world, where a javascript: link works too
    await runInTab(tabId, useDepartmentsPage, [departmentId], 'MAIN');
    // Connecting leaves the list for the department's home page
    await waitForTab(tabId, deadline, (tab) => !DEPARTMENTS_PAGE.test(tab.url ?? ''));
}

/** Connects back to the department that was connected before. Returns whether it did. */
const switchBack = (tabId, previous) =>
    connectDepartment(tabId, previous, Date.now() + SWITCH_BACK_TIMEOUT_MS).then(() => true, () => false);

/**
 * Runs `work(page)` with the chosen department connected; `page` is its constraints page, which `url` opens
 * and which tells the connected department. Without `departmentId` it works on the connected one. Then it
 * connects back to the department that was connected before, unless `stay`; a failure always connects back.
 */
async function withDepartment(tabId, url, departmentId, deadline, work, stay = false) {
    let previous = null;
    let page = null;
    try {
        page = await waitForWeek(tabId, deadline);
        if (departmentId && page.departmentId !== departmentId) {
            previous = page.departmentId || null;
            page = null;
        }
    } catch (error) {
        // No department yet: the list decides whether the user is signed in
        if (!departmentId || !['no_department', 'not_ready'].includes(error.code)) throw error;
    }
    if (page) return { ...await work(page), switchedBack: true };
    let result;
    try {
        await connectDepartment(tabId, departmentId, deadline);
        await chrome.tabs.update(tabId, { url });
        page = await waitForWeek(tabId, deadline);
        // Never hand over another department's week
        if (page.departmentId !== departmentId) throw new ReadError('wrong_department');
        result = await work(page);
    } catch (error) {
        // Outside the list nothing was pressed, so nothing was switched
        if (previous && error.code !== 'department_not_found' && !await switchBack(tabId, previous)) {
            throw new ReadError('left_switched');
        }
        throw error;
    }
    return { ...result, switchedBack: !previous || (!stay && await switchBack(tabId, previous)) };
}

/**
 * Opens the week's board of the connected department, which must be `departmentId`. Returns { board }, or
 * { groups } when there are several employee groups to choose from and `groupId` isn't given. With `toFill` it
 * also waits until Mishmarot lets people be placed.
 */
async function openBoard(tabId, weekStart, departmentId, groupId, deadline, toFill = false) {
    const found = await runInTab(tabId, findBoard, [], 'ISOLATED', SLOW_SCRIPT_TIMEOUT_MS);
    if (!found) throw new ReadError('no_board');
    if (found.departmentId !== departmentId) throw new ReadError('wrong_department');
    if (!SHIFT_BOARD.test(found.screen)) throw new ReadError('unsupported_board');
    const group = groupId ?? (found.groups.length === 1 ? found.groups[0].id : null);
    if (group === null && found.groups.length > 1) return { groups: found.groups };
    if (!found.groups.some(({ id }) => id === group)) throw new ReadError('no_board');

    const query = new URLSearchParams({
        ss: shownSunday(weekStart), groupId: group, depIdOfConnectedBycurrMember: departmentId,
    });
    await chrome.tabs.update(tabId, { url: `https://s3.mishmarot.co.il/light_m_shibutznew.asp?${query}` });
    let board;
    try {
        board = await waitForTab(tabId, deadline, async (tab) => {
            if (LOCKED_BOARD.test(tab.url ?? '')) throw new ReadError('board_locked');
            // Still on the page before it, or not all there yet
            if (tab.status !== 'complete' || !BOARD_PAGE.test(tab.url ?? '')) return null;
            const read = await runInTab(tabId, readBoard, [], 'MAIN');
            return read?.found && (read.canPlace || !toFill) ? read : null;
        });
    } catch (error) {
        // Signed in, since the constraints page opened just before
        throw error.code === 'not_ready' ? new ReadError('no_board') : error;
    }
    if (board.departmentId !== departmentId) throw new ReadError('wrong_department');
    const dates = datesOf(weekStart);
    const shown = new Set(board.rows.flatMap(({ days }) => days.map(({ date }) => date)));
    if (!dates.every((date) => shown.has(date))) throw new ReadError('wrong_board');
    return {
        board: {
            groupId: group,
            savesByItself: board.savesByItself,
            // A monthly board shows more than the week
            rows: board.rows.map((row) => ({ ...row, days: row.days.filter(({ date }) => dates.includes(date)) })),
            employees: board.employees,
        },
    };
}

/** Fills the places one by one. Stops when the tab doesn't answer: that placement may or may not be there. */
async function fillPlaces(tabId, placements) {
    const results = [];
    for (const placement of placements) {
        const answered = results.at(-1)?.status !== 'unknown' && results.at(-1)?.status !== 'not_tried';
        results.push(answered
            ? await runInTab(tabId, fillPlace, [placement], 'MAIN', SLOW_SCRIPT_TIMEOUT_MS) ?? { status: 'unknown' }
            : { status: 'not_tried' });
    }
    return results;
}

/** Runs `read(tabId)` in a background tab. Closes it, or shows it when the user has to act there or with `keep`. */
async function inTab(url, read, keep = false) {
    const { id: tabId } = await chrome.tabs.create({ url, active: false });
    let shown = null;
    try {
        const answer = await read(tabId);
        if (keep) shown = { active: true };
        return answer;
    } catch (error) {
        if (!(error instanceof ReadError)) throw error;
        if (error.code === 'not_ready') shown = { active: true };
        if (error.code === 'no_department') shown = { active: true, url: DEPARTMENTS_URL };
        return { ok: false, code: error.code };
    } finally {
        await (shown ? chrome.tabs.update(tabId, shown) : chrome.tabs.remove(tabId)).catch(() => {});
    }
}

const isNumber = (value) => typeof value === 'string' && /^\d{1,10}$/.test(value);
const isNumberOrNull = (value) => value === null || isNumber(value);

export async function readWeek(weekStart, departmentId = null) {
    const url = weekUrl(weekStart);
    if (!url || !isNumberOrNull(departmentId)) return { ok: false, code: 'bad_request' };

    return inTab(url, async (tabId) => ({
        ok: true,
        ...await withDepartment(tabId, url, departmentId, Date.now() + READ_TIMEOUT_MS, async ({ html }) => ({ html })),
    }));
}

export async function readWeekBoard(weekStart, departmentId = null, groupId = null) {
    const url = weekUrl(weekStart);
    if (!url || !isNumberOrNull(departmentId) || !isNumberOrNull(groupId)) return { ok: false, code: 'bad_request' };

    return inTab(url, async (tabId) => {
        const deadline = Date.now() + BOARD_TIMEOUT_MS;
        return {
            ok: true,
            ...await withDepartment(tabId, url, departmentId, deadline, (page) =>
                openBoard(tabId, weekStart, page.departmentId, groupId, deadline)),
        };
    });
}

const isPlacement = (placement, dates) => isNumber(placement?.shiftId) && dates.includes(placement.date)
    && typeof placement.employeeId === 'string' && /^[\w-]{1,20}$/.test(placement.employeeId)
    && Array.isArray(placement.knownShiftIds) && placement.knownShiftIds.every(isNumber);

export async function fillWeekBoard(weekStart, departmentId, groupId, placements) {
    const url = weekUrl(weekStart);
    if (!url || !isNumberOrNull(departmentId) || !isNumber(groupId) || !Array.isArray(placements)
        || placements.length === 0 || placements.length > MAX_PLACEMENTS
        || !placements.every((placement) => isPlacement(placement, datesOf(weekStart)))) {
        return { ok: false, code: 'bad_request' };
    }
    return inTab(url, async (tabId) => {
        const deadline = Date.now() + BOARD_TIMEOUT_MS;
        const { results } = await withDepartment(tabId, url, departmentId, deadline, async (page) => {
            const { board } = await openBoard(tabId, weekStart, page.departmentId, groupId, deadline, true);
            if (board.savesByItself) throw new ReadError('autosave_on');
            return { results: await fillPlaces(tabId, placements) };
        }, true);
        return { ok: true, results };
    }, true);
}

export const listDepartments = () => inTab(DEPARTMENTS_URL, async (tabId) => {
    try {
        return { ok: true, departments: await waitForDepartments(tabId, Date.now() + LIST_TIMEOUT_MS) };
    } catch (error) {
        const tab = await chrome.tabs.get(tabId).catch(() => null);
        const opened = error.code === 'not_ready' && DEPARTMENTS_PAGE.test(tab?.url ?? '');
        // Answered here, so the tab closes: only a sync brings Mishmarot to the front
        return { ok: false, code: opened ? 'unreadable_list' : error.code ?? 'failed' };
    }
});

export async function handleMessage(message, sender) {
    if (!isAllowedOrigin(sender?.origin)) return { ok: false, code: 'forbidden' };
    if (message?.type === 'ping') return { ok: true, version: chrome.runtime.getManifest().version };
    if (message?.type === 'read_week') return readWeek(message.weekStart, message.departmentId ?? null);
    if (message?.type === 'list_departments') return listDepartments();
    if (message?.type === 'read_board') {
        return readWeekBoard(message.weekStart, message.departmentId ?? null, message.groupId ?? null);
    }
    if (message?.type === 'fill_board') {
        return fillWeekBoard(message.weekStart, message.departmentId ?? null, message.groupId, message.placements);
    }
    return { ok: false, code: 'bad_request' };
}

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
    handleMessage(message, sender).then(sendResponse, (error) => {
        console.error('AutoShift: reading Mishmarot failed', error);
        sendResponse({ ok: false, code: 'failed' });
    });
    return true;  // The answer comes later
});
