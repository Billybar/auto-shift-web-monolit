// The board part of the browser extension (extension/board.js and its messages in background.js)
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

interface Placement { shiftId: string; date: string; employeeId: string; knownShiftIds: string[] }
interface BoardModule {
    findBoard: () => Promise<{ departmentId: string; screen: string; groups: unknown }>;
    readBoard: () => { found: boolean; canPlace: boolean; departmentId: string; savesByItself: boolean; employees: string[]; rows: { shiftId: string; name: string; days: { date: string; places: (string | null)[] }[] }[] };
    fillPlace: (placement: Placement) => { status: string; message?: string };
}
interface Background {
    handleMessage: (message: unknown, sender: { origin?: string }) => Promise<{ ok: boolean; code?: string; [key: string]: unknown }>;
}
const modules = import.meta.glob('../../../extension/*.js');
const load = async <T>(name: string) => await modules[`../../../extension/${name}`]() as T;

const ORIGIN = { origin: 'https://autoshift.co.il' };
const WEEK = '2026-11-01';
const DATES = Array.from({ length: 7 }, (_, i) => `2026-11-0${i + 1}`);

/** One cell of row T on day D. `data-ss` is a day behind the real date, as on the real board. */
const cell = (row: number, day: number, places: string[]) => `
    <td id="td-${row}-${day}" data-ss="10/${day}/2026" actual-data-ss="${day === 0 ? '10/31/2026' : `11/${day}/2026`}"
        data-defaulthourstart="06:45" data-defaulthourend="15:00">
        <input type="hidden" id="tmishId-${day}-${row}" value="${places.length}">
        ${places.map((employee, i) => `
            <div id="ombo-${row}-${day}-${i + 1}" title="SECRET"></div>
            <input type="hidden" id="combo-${row}-${day}-${i + 1}" value="${employee}">`).join('')}
    </td>`;

/** A synthetic board: two identical rows, days 0 (the day before) to 2, and its own reaction to the clicks. */
const showBoard = (sunday1 = [''], sunday2 = ['102']) => {
    document.body.innerHTML = `
        <table><tr>${cell(1, 0, ['102'])}${cell(1, 1, sunday1)}${cell(1, 2, ['0', '0101'])}</tr>
        <tr>${cell(2, 0, [])}${cell(2, 1, sunday2)}${cell(2, 2, [])}</tr></table>
        <a id="oved-1">SECRET</a><a id="oved-2">SECRET</a><a id="oved-3">SECRET</a>
        <div id="modalWindow2" style="display:none"><span class="close-pop-icon"></span><div class="modalWindow2Text"></div></div>
        <button id="B8"></button><button name="B9"></button>`;
    vi.stubGlobal('shifts', [undefined, { shiftId: 877, shiftShow: 'מאבטח <b>בוקר</b>' }, { shiftId: 878, shiftShow: 'מאבטח בוקר' }]);
    vi.stubGlobal('ovedData', [undefined, { ovedId: '0101', ovedName: 'SECRET' }, { ovedId: '102 ' }, { ovedId: '103' }]);
    vi.stubGlobal('depId', 37);

    let picked: HTMLElement | null = null;
    const events: string[] = [];
    const onPlace = vi.fn();
    for (const box of document.querySelectorAll<HTMLElement>('[id^="ombo-"]')) {
        box.addEventListener('mousedown', () => events.push('down'));
        box.addEventListener('click', () => { events.push('click'); picked = box; });
    }
    document.querySelectorAll<HTMLElement>('[id^="oved-"]').forEach((link, i) => link.addEventListener('click', () => {
        if (onPlace() !== false) document.querySelector<HTMLInputElement>(`#c${picked!.id}`)!.value = ['0101', '102 ', '103'][i];
    }));
    const modal = document.getElementById('modalWindow2')!;
    modal.querySelector<HTMLElement>('.close-pop-icon')!.addEventListener('click', () => { modal.style.display = 'none'; });
    const warn = (text: string) => { modal.style.display = 'block'; modal.querySelector('.modalWindow2Text')!.textContent = text; };
    const saved = vi.fn();
    document.querySelectorAll('button').forEach(button => button.addEventListener('click', saved));
    return { onPlace, events, warn, modal, saved };
};
const valueOf = (id: string) => document.querySelector<HTMLInputElement>(`#${id}`)!.value;
const place = (employeeId: string, extra: Partial<Placement> = {}): Placement =>
    ({ shiftId: '877', date: WEEK, employeeId, knownShiftIds: ['877', '878'], ...extra });

describe('extension/board.js', () => {
    let board: BoardModule;
    beforeEach(async () => { board = await load<BoardModule>('board.js'); });
    afterEach(() => { document.body.innerHTML = ''; vi.unstubAllGlobals(); });

    it('reads the rows, days and numbers, and nothing personal', () => {
        showBoard();
        const read = board.readBoard();
        expect(read).toMatchObject({ found: true, departmentId: '37', savesByItself: false, employees: ['0101', '102', '103'] });
        expect(read.rows.map(({ shiftId, name }) => [shiftId, name])).toEqual([['877', 'מאבטח בוקר'], ['878', 'מאבטח בוקר']]);
        expect(read.rows[0].days).toEqual([
            { date: '2026-11-01', start: '06:45', end: '15:00', places: [null] },
            { date: '2026-11-02', start: '06:45', end: '15:00', places: [null, '0101'] },
        ]);
        expect(JSON.stringify(read)).not.toContain('SECRET');
    });

    it('finds no board on another page', () => {
        expect(board.readBoard()).toEqual({ found: false });
    });

    it('says when Mishmarot saves the board by itself', () => {
        showBoard();
        vi.stubGlobal('insertUpdateDeleteShibutz_autoSaveSidurInterval', -2);
        expect(board.readBoard().savesByItself).toBe(true);
        vi.stubGlobal('insertUpdateDeleteShibutz_autoSaveSidurInterval', -1);
        vi.stubGlobal('isAutoSaveSidurIntervalActive', true);
        expect(board.readBoard().savesByItself).toBe(true);
    });

    it("knows that nobody can be placed until the department's members have come", () => {
        showBoard();
        vi.stubGlobal('membersActiveInDeps', []);
        expect(board.readBoard()).toMatchObject({ found: true, canPlace: false });
        vi.stubGlobal('membersActiveInDeps', [{}]);
        expect(board.readBoard()).toMatchObject({ found: true, canPlace: true });
    });

    it('places an employee by the clicks of a person, and never saves', () => {
        const { events, saved } = showBoard();
        expect(board.fillPlace(place('0101'))).toEqual({ status: 'added' });
        expect(valueOf('combo-1-1-1')).toBe('0101');
        expect(events).toEqual(['down', 'click']);
        expect(saved).not.toHaveBeenCalled();
    });

    it("works with the board's Prototype.js, whose Array.from ignores the mapping function", () => {
        showBoard();
        const { from } = Array;
        Array.from = ((items: ArrayLike<unknown>) => from(items)) as typeof Array.from;
        try {
            expect(board.fillPlace(place('0101'))).toEqual({ status: 'added' });
        } finally {
            Array.from = from;
        }
    });

    it('takes only a free place, and leaves who is there', () => {
        showBoard(['0101']);
        expect(board.fillPlace(place('0101'))).toEqual({ status: 'already' });
        expect(board.fillPlace(place('103'))).toEqual({ status: 'taken' });
        expect(valueOf('combo-1-1-1')).toBe('0101');
        // '0' is a free place too
        expect(board.fillPlace(place('103', { date: '2026-11-02' }))).toEqual({ status: 'added' });
        expect(valueOf('combo-1-2-1')).toBe('103');
    });

    it('leaves somebody Mishmarot has in another shift that day', () => {
        const { events } = showBoard();
        expect(board.fillPlace(place('102', { knownShiftIds: ['877'] }))).toEqual({ status: 'busy' });
        expect(events).toEqual([]);
        // AutoShift has them there as well
        expect(board.fillPlace(place('102'))).toEqual({ status: 'added' });
    });

    it('says when the row, the day or the employee is not on the board', () => {
        showBoard();
        for (const missing of [{ shiftId: '1' }, { date: '2026-11-05' }, { date: '2026-10-31' }, { employeeId: '101' }]) {
            expect(board.fillPlace(place('0101', missing))).toEqual({ status: 'missing' });
        }
    });

    it('reports what Mishmarot says, whether or not it took the placement', () => {
        const { onPlace, warn, modal } = showBoard();
        const native = window.confirm;
        onPlace.mockImplementationOnce(() => { warn('7 ימים ברצף'); });
        expect(board.fillPlace(place('0101'))).toEqual({ status: 'added', message: '7 ימים ברצף' });
        expect(modal.style.display).toBe('none');

        onPlace.mockImplementationOnce(() => {
            const { alert: tell, confirm: ask } = window;
            tell('לא מקושר');
            return ask('להמשיך?');
        });
        expect(board.fillPlace(place('103', { date: '2026-11-02' }))).toEqual({ status: 'refused', message: 'לא מקושר · להמשיך?' });
        expect(window.confirm).toBe(native);
    });

    it('asks which board the department has', async () => {
        const answers: Record<string, unknown> = {
            getShibutzScreenForCurrentDep: { shibutzScreen: 'light_m_shibutzNew.asp' },
            getSchedulableGroupsForCurrentDep: { depId: 37, groups: [{ id: 1, name: 'כולם', extra: 'SECRET' }] },
        };
        vi.stubGlobal('fetch', vi.fn(async (_url: string, { body }: { body: string }) =>
            new Response(JSON.stringify(answers[body.replace('action=', '')]), { headers: { 'Content-Type': 'text/html; Charset=utf-8' } })));
        expect(await board.findBoard())
            .toEqual({ departmentId: '37', screen: 'light_m_shibutzNew.asp', groups: [{ id: '1', name: 'כולם' }] });
    });
});

describe('the board messages of extension/background.js', () => {
    const tabs = { create: vi.fn(), get: vi.fn(), remove: vi.fn(), update: vi.fn() };
    const executeScript = vi.fn();
    const LIST = 'https://s3.mishmarot.co.il/a_dep.asp';
    let background: Background;
    let url: string;
    let connected: string;
    let connects: string[];
    // What each function answers in the tab; a test replaces the ones it is about
    let answers: Record<string, (...args: never[]) => unknown>;

    const go = (target: string) => { url = target; };
    const boardOf = (extra = {}) => ({
        found: true, canPlace: true, departmentId: connected, savesByItself: false, employees: ['0101'],
        rows: [{ shiftId: '877', name: 'בוקר', days: ['2026-10-31', ...DATES].map(date => ({ date, start: '', end: '', places: [null] })) }],
        ...extra,
    });

    beforeEach(async () => {
        vi.useFakeTimers();
        vi.stubGlobal('chrome', {
            tabs, scripting: { executeScript },
            runtime: { onMessageExternal: { addListener: vi.fn() }, getManifest: () => ({ version: '1' }) },
        });
        connected = '37';
        connects = [];
        tabs.create.mockImplementation(async (options: { url: string }) => { go(options.url); return { id: 7 }; });
        tabs.update.mockImplementation(async (_id: number, change: { url?: string }) => { if (change.url) go(change.url); });
        tabs.get.mockImplementation(async () => ({ status: 'complete', url }));
        tabs.remove.mockResolvedValue(undefined);
        answers = {
            readConstraintsPage: () => ({ found: url.includes('m_change'), html: 'x', departmentId: connected }),
            useDepartmentsPage: (id: string | null) => {
                if (url !== LIST) return [];
                if (id) { connected = id; connects.push(id); go('https://s3.mishmarot.co.il/Index123.asp'); }
                return [{ id: '37', name: 'א' }, { id: '39', name: 'ב' }];
            },
            findBoard: () => ({ departmentId: connected, screen: 'light_m_shibutzNew.asp', groups: [{ id: '1', name: 'כולם' }] }),
            readBoard: () => (url.includes('light_m_shibutznew') ? boardOf() : { found: false }),
            fillPlace: () => ({ status: 'added' }),
        };
        executeScript.mockImplementation(async ({ func, args }: { func: { name: string }; args: never[] }) =>
            [{ result: answers[func.name](...args) }]);
        background = await load<Background>('background.js');
    });
    afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

    const ask = async (message: object) => {
        const answer = background.handleMessage({ weekStart: WEEK, departmentId: '37', ...message }, ORIGIN);
        await vi.advanceTimersByTimeAsync(180_000);
        return answer;
    };
    const read = (extra = {}) => ask({ type: 'read_board', ...extra });
    const placement = place('0101', { knownShiftIds: ['877'] });
    const fill = (extra = {}) => ask({ type: 'fill_board', groupId: '1', placements: [placement], ...extra });

    it('reads the week in a background tab, closes it and connects back', async () => {
        connected = '39';
        const answer = await read();
        expect(answer).toMatchObject({ ok: true, switchedBack: true, board: { groupId: '1', employees: ['0101'] } });
        // Only the asked week
        expect((answer.board as { rows: { days: { date: string }[] }[] }).rows[0].days.map(({ date }) => date)).toEqual(DATES);
        expect(connects).toEqual(['37', '39']);
        expect(tabs.remove).toHaveBeenCalledWith(7);
        expect(tabs.update.mock.calls.map(([, { url: target }]) => target)).toContain(
            'https://s3.mishmarot.co.il/light_m_shibutznew.asp?ss=11%2F1%2F2026&groupId=1&depIdOfConnectedBycurrMember=37');
    });

    it('asks for the employee group when there are several', async () => {
        const groups = [{ id: '1', name: 'א' }, { id: '2', name: 'ב' }];
        answers.findBoard = () => ({ departmentId: '37', screen: 'light_m_shibutzNew.asp', groups });
        expect(await read()).toEqual({ ok: true, groups, switchedBack: true });
        expect(await read({ groupId: '2' })).toMatchObject({ ok: true, board: { groupId: '2' } });
        expect(await read({ groupId: '3' })).toEqual({ ok: false, code: 'no_board' });
    });

    it.each<[string, () => void]>([
        ['no_board', () => { answers.findBoard = () => null; }],
        ['no_board', () => { answers.readBoard = () => ({ found: false }); }],
        ['wrong_department', () => { answers.readBoard = () => boardOf({ departmentId: '39' }); }],
        ['wrong_department', () => { answers.findBoard = () => ({ departmentId: '39', screen: 'light_m_shibutzNew.asp', groups: [] }); }],
        ['unsupported_board', () => { answers.findBoard = () => ({ departmentId: '37', screen: 'light_m_shibutz.asp', groups: [] }); }],
        ['wrong_board', () => { answers.readBoard = () => boardOf({ rows: [{ shiftId: '1', name: '', days: [{ date: '2026-11-08', places: [] }] }] }); }],
        ['board_locked', () => {
            tabs.update.mockImplementation(async (_id: number, change: { url?: string }) => {
                go(change.url!.replace('light_m_shibutznew', 'sidurAvoda2'));
            });
        }],
    ])('fails with %s, before filling anything', async (code, arrange) => {
        const fillPlace = vi.fn();
        answers.fillPlace = fillPlace;
        arrange();
        expect(await read()).toEqual({ ok: false, code });
        expect(await fill()).toEqual({ ok: false, code });
        expect(fillPlace).not.toHaveBeenCalled();
        expect(tabs.remove).toHaveBeenCalledTimes(2);
    });

    it('fills, shows the tab and stays connected to the department', async () => {
        connected = '39';
        expect(await fill({ placements: [placement, { ...placement, date: '2026-11-02' }] }))
            .toEqual({ ok: true, results: [{ status: 'added' }, { status: 'added' }] });
        expect(connects).toEqual(['37']);
        expect(tabs.remove).not.toHaveBeenCalled();
        expect(tabs.update).toHaveBeenLastCalledWith(7, { active: true });
        expect(executeScript).toHaveBeenLastCalledWith(expect.objectContaining({ world: 'MAIN', args: [expect.objectContaining({ date: '2026-11-02' })] }));
    });

    it('waits to fill, but not to read, until people can be placed', async () => {
        let reads = 0;
        const slowBoard = () => (url.includes('shibutznew') ? boardOf({ canPlace: (reads += 1) > 3 }) : { found: false });
        const fillPlace = vi.fn(() => ({ status: reads > 3 ? 'added' : 'refused' }));
        answers = { ...answers, fillPlace, readBoard: slowBoard };
        expect(await read()).toMatchObject({ ok: true });
        expect(reads).toBe(1);
        expect(await fill()).toEqual({ ok: true, results: [{ status: 'added' }] });

        fillPlace.mockClear();
        answers.readBoard = () => (url.includes('shibutznew') ? boardOf({ canPlace: false }) : { found: false });
        expect(await fill()).toEqual({ ok: false, code: 'no_board' });
        expect(fillPlace).not.toHaveBeenCalled();
    });

    it('never fills a board that saves itself, and connects back', async () => {
        connected = '39';
        const fillPlace = vi.fn();
        answers = { ...answers, fillPlace, readBoard: () => (url.includes('shibutznew') ? boardOf({ savesByItself: true }) : { found: false }) };
        expect(await fill()).toEqual({ ok: false, code: 'autosave_on' });
        expect(fillPlace).not.toHaveBeenCalled();
        expect(connects).toEqual(['37', '39']);
    });

    it('stops when the tab does not answer', async () => {
        answers.fillPlace = vi.fn().mockReturnValueOnce({ status: 'added' }).mockReturnValueOnce(null);
        expect(await fill({ placements: [placement, placement, placement, placement] })).toEqual({
            ok: true, results: [{ status: 'added' }, { status: 'unknown' }, { status: 'not_tried' }, { status: 'not_tried' }],
        });
        expect(answers.fillPlace).toHaveBeenCalledTimes(2);
    });

    it('refuses a bad request without opening a tab', async () => {
        const bad = { ok: false, code: 'bad_request' };
        expect(await read({ groupId: '1&x' })).toEqual(bad);
        expect(await read({ weekStart: '2026-11-02' })).toEqual(bad);
        for (const extra of [
            { groupId: undefined }, { placements: [] }, { placements: 'x' }, { placements: [null] },
            { placements: [{ ...placement, date: '2026-11-08' }] }, { placements: [{ ...placement, employeeId: '<b>' }] },
            { placements: [{ ...placement, knownShiftIds: undefined }] },
        ]) expect(await fill(extra)).toEqual(bad);
        expect(tabs.create).not.toHaveBeenCalled();
    });
});
