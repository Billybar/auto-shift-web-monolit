/**
 * The scheduling board (light_m_shibutznew.asp). Like page.js, each function runs inside the Mishmarot tab
 * (chrome.scripting.executeScript sends its source there), so it must not use anything from outside its own body.
 *
 * The board is one form that Mishmarot stores only when its save button is pressed. Nothing here may press
 * save or publish, submit the form, or add a place to a cell (`addMoreBox` is sent to the server right away).
 *
 * In the page's world ('MAIN') the built-ins are the page's too. The board loads Prototype.js 1.7, whose
 * `Array.from` ignores the mapping function, so don't use `Array.from` here.
 */

/**
 * Which board page and which employee groups the connected department has: the two read-only questions
 * Mishmarot's own menu asks. Runs on any signed-in page. Returns { departmentId, screen, groups: [{ id, name }] }.
 */
export async function findBoard() {
    const ask = async (action) => {
        const response = await fetch('/restricted/ajaxProcedures.asp', {
            method: 'POST',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest' },
            body: `action=${action}`,
        });
        // fetch would always read it as UTF-8
        const charset = /charset=([\w-]+)/i.exec(response.headers.get('Content-Type') ?? '')?.[1] ?? 'utf-8';
        return JSON.parse(new TextDecoder(charset).decode(await response.arrayBuffer()));
    };
    const [board, department] = await Promise.all([
        ask('getShibutzScreenForCurrentDep'), ask('getSchedulableGroupsForCurrentDep'),
    ]);
    return {
        departmentId: String(department?.depId ?? ''),
        screen: String(board?.shibutzScreen ?? ''),
        groups: (department?.groups ?? []).map(({ id, name }) => ({ id: String(id), name: String(name ?? '') })),
    };
}

/**
 * What the board holds, from the page's own variables, so it runs in the page's world ('MAIN'). Returns
 * { found: false } until the board has loaded, else { found, canPlace, departmentId, savesByItself, rows, employees }:
 *   canPlace: whether the department's members are there too. The page asks for them after it has loaded, and
 *         until they come Mishmarot refuses to place anybody ("the employee isn't linked to the department")
 *   rows: [{ shiftId, name, days: [{ date: 'YYYY-MM-DD', start, end, places }] }], where a place is the
 *         number of the employee in it, or null when it is free
 *   employees: the numbers that can be placed on this board
 * No names of people, tokens or emails.
 */
export function readBoard() {
    /* global shifts, ovedData, depId, membersActiveInDeps, insertUpdateDeleteShibutz_autoSaveSidurInterval, isAutoSaveSidurIntervalActive */
    if (document.readyState !== 'complete' || typeof shifts === 'undefined' || typeof ovedData === 'undefined'
        || !document.querySelector('[id^="tmishId-"]')) return { found: false };

    const rows = [];
    for (let row = 1; row < shifts.length; row += 1) {
        if (!shifts[row]) continue;
        const days = [];
        // Day 0 is the day before the week, which can't be edited here. A cell's `data-ss` is another date
        for (const cell of document.querySelectorAll(`td[id^="td-${row}-"][actual-data-ss]`)) {
            const day = Number(cell.id.split('-')[2]);
            const [month, date, year] = cell.getAttribute('actual-data-ss').split('/');
            if (!(day >= 1) || !year) continue;
            const places = [];
            const count = Number(document.getElementById(`tmishId-${day}-${row}`)?.value) || 0;
            for (let place = 1; place <= count; place += 1) {
                const holder = document.getElementById(`combo-${row}-${day}-${place}`);
                const box = document.getElementById(`ombo-${row}-${day}-${place}`);
                if (!holder || !box || getComputedStyle(box).display === 'none') continue;
                const employee = holder.value.trim();
                places.push(employee === '' || employee === '0' ? null : employee);
            }
            days.push({
                date: `${year}-${month.padStart(2, '0')}-${date.padStart(2, '0')}`,
                start: cell.getAttribute('data-defaulthourstart') ?? '',
                end: cell.getAttribute('data-defaulthourend') ?? '',
                places,
            });
        }
        // The name may hold markup
        const name = new DOMParser().parseFromString(String(shifts[row].shiftShow ?? ''), 'text/html').body.textContent;
        rows.push({ shiftId: String(shifts[row].shiftId), name: name.replace(/\s+/g, ' ').trim(), days });
    }
    return {
        found: true,
        canPlace: typeof membersActiveInDeps === 'undefined' || membersActiveInDeps?.length > 0,
        departmentId: typeof depId === 'undefined' ? '' : String(depId),
        // Stored without the save button: on every change (-2), or on a timer
        savesByItself: (typeof insertUpdateDeleteShibutz_autoSaveSidurInterval !== 'undefined'
                && Number(insertUpdateDeleteShibutz_autoSaveSidurInterval) === -2)
            || (typeof isAutoSaveSidurIntervalActive !== 'undefined' && !!isAutoSaveSidurIntervalActive),
        rows,
        employees: [...ovedData].filter(Boolean).map(({ ovedId }) => String(ovedId ?? '').trim()).filter(Boolean),
    };
}

/**
 * Puts an employee in a free place, as a person does: a click on the place, then one on the employee's
 * name. Runs in the page's world. `knownShiftIds` are the rows AutoShift has the employee in that day;
 * in any other row, somebody placed them in Mishmarot, so they are left as they are.
 *
 * Returns { status, message? }, where `message` is what Mishmarot said meanwhile:
 *   'added', 'already' (was there), 'busy' (in another row that day), 'taken' (no free place),
 *   'missing' (no such row, day or employee on the board) or 'refused' (Mishmarot didn't take it).
 */
export function fillPlace({ shiftId, date, employeeId, knownShiftIds }) {
    const [year, month, dayOfMonth] = date.split('-').map(Number);
    const shownDate = `${month}/${dayOfMonth}/${year}`;
    const holdersOf = (row) => {
        const cell = [...document.querySelectorAll(`td[id^="td-${row}-"]`)].find((element) =>
            element.getAttribute('actual-data-ss') === shownDate && Number(element.id.split('-')[2]) >= 1);
        if (!cell) return null;
        const day = cell.id.split('-')[2];
        const count = Number(document.getElementById(`tmishId-${day}-${row}`)?.value) || 0;
        const holders = [];
        for (let place = 1; place <= count; place += 1) {
            const holder = document.getElementById(`combo-${row}-${day}-${place}`);
            if (holder) holders.push(holder);
        }
        return holders;
    };
    const holds = (holder) => holder.value.trim() === employeeId;

    const rowOf = (id) => shifts.findIndex((shift, index) => index > 0 && shift && String(shift.shiftId) === id);
    const holders = holdersOf(rowOf(shiftId));
    const employee = [...ovedData].findIndex((entry, index) => index > 0 && String(entry?.ovedId ?? '').trim() === employeeId);
    const employeeLink = document.getElementById(`oved-${employee}`);
    if (!holders || !employeeLink) return { status: 'missing' };
    if (holders.some(holds)) return { status: 'already' };
    const isBusy = shifts.some((shift, index) =>
        index > 0 && shift && !knownShiftIds.includes(String(shift.shiftId)) && holdersOf(index)?.some(holds));
    if (isBusy) return { status: 'busy' };

    // The visible box of combo-T-D-N is ombo-T-D-N
    const boxOf = (holder) => document.getElementById(holder.id.slice(1));
    const holder = holders.find((element) => ['', '0'].includes(element.value.trim())
        && boxOf(element) && getComputedStyle(boxOf(element)).display !== 'none');
    if (!holder) return { status: 'taken' };

    const messages = [];
    const say = (text) => {
        const line = String(text ?? '').replace(/\s+/g, ' ').trim().slice(0, 300);
        if (line && !messages.includes(line)) messages.push(line);
    };
    // Mishmarot's two message windows. Read and closed by their own X, so each message goes with its placement
    const readWindows = (keep) => {
        for (const [id, text, close] of [
            ['modalWindow2', '.modalWindow2Text', '.close-pop-icon'],
            ['popUpBox_generalAlert', '.popUpBox_Content', '.popUpBox-btn-close'],
        ]) {
            const shown = document.getElementById(id);
            // Closing one can open the next
            for (let turn = 0; shown && getComputedStyle(shown).display !== 'none' && turn < 5; turn += 1) {
                if (keep) say(shown.querySelector(text)?.innerText ?? shown.querySelector(text)?.textContent);
                const x = shown.querySelector(close);
                if (!x) break;
                x.click();
            }
        }
    };
    const press = (element) => {
        for (const type of ['mousedown', 'mouseup']) {
            element.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
        }
        element.click();
    };

    const { alert, confirm, prompt } = window;
    // A dialog would hold the tab until somebody answers it. A question gets "no", and is reported
    window.alert = say;
    window.confirm = (question) => { say(question); return false; };
    window.prompt = (question) => { say(question); return null; };
    try {
        readWindows(false);
        press(boxOf(holder));
        press(employeeLink);
        readWindows(true);
    } finally {
        Object.assign(window, { alert, confirm, prompt });
    }
    return {
        status: holds(holder) ? 'added' : 'refused',
        ...(messages.length > 0 && { message: messages.join(' · ') }),
    };
}
