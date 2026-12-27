import { readConstraintsPage, useDepartmentsPage } from './page.js';

/**
 * The messages the AutoShift page can send (frontend/src/lib/mishmarotExtension.ts):
 *   { type: 'ping' }             → { ok: true, version }
 *   { type: 'list_departments' } → { ok: true, departments: [{ id, name }] }
 *   { type: 'read_week', weekStart: 'YYYY-MM-DD', departmentId? } → { ok: true, html, switchedBack }
 *     Connects to the department first when another one is connected, and back to that one at the end
 *     (`switchedBack` is false when that failed). Without `departmentId` it reads the connected one.
 * A failure is { ok: false, code }: 'forbidden', 'bad_request', 'not_ready' (the page isn't there: signed
 * out, or a bot check), 'no_department' (signed in to the management level, with no department connected),
 * 'unreadable_list' (the departments page opened, but no list was recognized on it),
 * 'department_not_found' (not in the user's list), 'wrong_department' (Mishmarot showed another one),
 * 'left_switched' (failed after connecting to the chosen department, and couldn't connect back),
 * 'tab_closed' (the tab went away before the reading ended), 'timeout' or 'failed'.
 */

const ALLOWED_ORIGINS = ['https://autoshift.co.il', 'https://www.autoshift.co.il'];
const LOCAL_ORIGIN = /^http:\/\/localhost(:\d+)?$/;

// For the whole reading, through all its pages
const READ_TIMEOUT_MS = 60_000;
const SWITCH_BACK_TIMEOUT_MS = 15_000;
const LIST_TIMEOUT_MS = 20_000;
// A script the tab doesn't answer (e.g. the page shows a dialog)
const SCRIPT_TIMEOUT_MS = 3_000;
// How long a loaded page may lack the table before we give up: a bot check reloads the page by itself
const TABLE_WAIT_MS = 6_000;
const POLL_MS = 400;

// Mishmarot redirects the constraints page here while no department is connected
const MANAGEMENT_HOME = /^https:\/\/s3\.mishmarot\.co\.il\/a_index123\.asp/i;
const DEPARTMENTS_URL = 'https://s3.mishmarot.co.il/a_dep.asp';
const DEPARTMENTS_PAGE = /^https:\/\/s3\.mishmarot\.co\.il\/a_dep\.asp/i;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export const isAllowedOrigin = (origin) => ALLOWED_ORIGINS.includes(origin) || LOCAL_ORIGIN.test(origin ?? '');

/** The constraints page of a week, or null when `weekStart` isn't a real 'YYYY-MM-DD' Sunday. */
export function weekUrl(weekStart) {
    if (typeof weekStart !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(weekStart)) return null;
    const date = new Date(`${weekStart}T00:00:00Z`);
    if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== weekStart || date.getUTCDay() !== 0) return null;
    const shown = `${date.getUTCMonth() + 1}/${date.getUTCDate()}/${date.getUTCFullYear()}`;
    return `https://s3.mishmarot.co.il/m_change.asp?bla=bla&sederBy=hagashot&ss=${shown}`;
}

/** Ends the reading with a failure code. */
class ReadError extends Error {
    constructor(code) {
        super(code);
        this.code = code;
    }
}

/** Runs a function of page.js in the tab, or null while it can't (still navigating, or another site). */
async function runInTab(tabId, func, args = [], world = 'ISOLATED') {
    try {
        const injections = await Promise.race([
            chrome.scripting.executeScript({ target: { tabId }, func, args, world }),
            sleep(SCRIPT_TIMEOUT_MS),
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

/** The chosen department's week, leaving the department that was connected before connected again. */
async function readDepartmentWeek(tabId, url, departmentId, deadline) {
    let previous = null;
    try {
        const page = await waitForWeek(tabId, deadline);
        if (!departmentId || page.departmentId === departmentId) return { html: page.html, switchedBack: true };
        previous = page.departmentId || null;
    } catch (error) {
        // No department yet: the list decides whether the user is signed in
        if (!departmentId || !['no_department', 'not_ready'].includes(error.code)) throw error;
    }
    let page;
    try {
        await connectDepartment(tabId, departmentId, deadline);
        await chrome.tabs.update(tabId, { url });
        page = await waitForWeek(tabId, deadline);
        // Never hand over another department's week
        if (page.departmentId !== departmentId) throw new ReadError('wrong_department');
    } catch (error) {
        // Outside the list nothing was pressed, so nothing was switched
        if (previous && error.code !== 'department_not_found' && !await switchBack(tabId, previous)) {
            throw new ReadError('left_switched');
        }
        throw error;
    }
    return { html: page.html, switchedBack: !previous || await switchBack(tabId, previous) };
}

/** Runs `read(tabId)` in a background tab. Closes it, or shows it when the user has to act there. */
async function inTab(url, read) {
    const { id: tabId } = await chrome.tabs.create({ url, active: false });
    let shown = null;
    try {
        return await read(tabId);
    } catch (error) {
        if (!(error instanceof ReadError)) throw error;
        if (error.code === 'not_ready') shown = { active: true };
        if (error.code === 'no_department') shown = { active: true, url: DEPARTMENTS_URL };
        return { ok: false, code: error.code };
    } finally {
        await (shown ? chrome.tabs.update(tabId, shown) : chrome.tabs.remove(tabId)).catch(() => {});
    }
}

export async function readWeek(weekStart, departmentId = null) {
    const url = weekUrl(weekStart);
    if (!url || (departmentId !== null && !/^\d{1,10}$/.test(departmentId))) return { ok: false, code: 'bad_request' };

    return inTab(url, async (tabId) => (
        { ok: true, ...await readDepartmentWeek(tabId, url, departmentId, Date.now() + READ_TIMEOUT_MS) }
    ));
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
    return { ok: false, code: 'bad_request' };
}

chrome.runtime.onMessageExternal.addListener((message, sender, sendResponse) => {
    handleMessage(message, sender).then(sendResponse, (error) => {
        console.error('AutoShift: reading Mishmarot failed', error);
        sendResponse({ ok: false, code: 'failed' });
    });
    return true;  // The answer comes later
});
