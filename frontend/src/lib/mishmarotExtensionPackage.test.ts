// The browser extension itself (extension/ at the repo root), which has no build or tests of its own.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { MISHMAROT_EXTENSION_ID } from './mishmarotExtension';

type Answer = { ok: boolean; code?: string; html?: string; version?: string; switchedBack?: boolean; departments?: unknown };
interface Background {
    weekUrl: (weekStart: unknown) => string | null;
    handleMessage: (message: unknown, sender: { origin?: string }) => Promise<Answer>;
}
interface Page {
    readConstraintsPage: () => { found: boolean; html: string; departmentId?: string };
    useDepartmentsPage: (connectId: string | null) => { id: string; name: string }[];
}

const modules = import.meta.glob('../../../extension/*.js');
const manifests = import.meta.glob<{ key: string }>('../../../extension/manifest.json', { eager: true, import: 'default' });
const load = async <T>(name: string) => await modules[`../../../extension/${name}`]() as T;

const ORIGIN = { origin: 'https://autoshift.co.il' };
const READ = { type: 'read_week', weekStart: '2026-11-01' };

const PAGE = `
    <div class="dep-name"> מחלקה </div>
    <input type="hidden" name="ss" value="11/1/2026"><input type="hidden" name="csrf" value="SECRET">
    <script>var authToken = 'SECRET'; var depId = '37';</script>
    <table>
        <tr class="ilutz-row" oved-id="0101">
            <td><a class="copyIlutsim" data-name="עובד" data-authcode="SECRET" href="/x?authCode=SECRET"></a>
                <a title="SECRET@example.com">עובד</a></td>
            <td><table class="tiv-table"><tr><td class="tiv-names background-color-ilutzim-cant" date="2026-11-1" tivid="1">
                <a href="/SECRET">בוקר</a></td></tr></table></td>
            <td><table class="tiv-table addSpecielDateClass"><tr><td>SECRET</td></tr></table></td>
            <td><span class="color-blue-over">שורה א<br>שורה <b onclick="SECRET">ב</b></span></td>
        </tr>
        <tr class="ilutz-row" oved-id="0101"><td>5</td></tr>
    </table>`;

describe('extension/page.js', () => {
    afterEach(() => { document.body.innerHTML = ''; });

    it('copies only what the import reads', async () => {
        document.body.innerHTML = PAGE;
        const { found, html, departmentId } = (await load<Page>('page.js')).readConstraintsPage();

        expect(found).toBe(true);
        expect(departmentId).toBe('37');
        expect(html).not.toContain('SECRET');
        // Read back in the live document: jest-dom refuses elements of another one
        document.body.innerHTML = new DOMParser().parseFromString(html, 'text/html').body.innerHTML;
        const copy = document.body;
        expect(copy.querySelector('input[name="ss"]')).toHaveAttribute('value', '11/1/2026');
        expect(copy.querySelector('.dep-name')).toHaveTextContent('מחלקה');
        expect(copy.querySelector('tr.ilutz-row[oved-id="0101"] a.copyIlutsim')).toHaveAttribute('data-name', 'עובד');
        const cell = copy.querySelector('td.tiv-names')!;
        expect(cell).toHaveClass('background-color-ilutzim-cant');
        expect(cell).toHaveAttribute('date', '2026-11-1');
        expect(cell).toHaveAttribute('tivid', '1');
        expect(copy.querySelectorAll('table.addSpecielDateClass')).toHaveLength(1);
        expect(copy.querySelector('span.color-blue-over')!.innerHTML).toBe('שורה א<br>שורה ב');
    });

    it('finds nothing on another page, such as the login', async () => {
        document.body.innerHTML = '<form><input name="user"></form>';
        expect((await load<Page>('page.js')).readConstraintsPage()).toEqual({ found: false, html: '' });
    });
});

// Built like the real page: the rows have one cell more than the titles (two for phones, against one), and
// two links that connect. Around it a layout table, as old pages have
const departmentRow = (id: string, name: string) => `
    <tr class="table-layout">
        <td data-th="שם המחלקה" class="desktop-collapse"><a href="A_dep.asp?depId=${id}&amp;URL=Index123.asp">${name} </a></td>
        <td data-th="" class="desktop-collapse"><a href="A_dep.asp?depId=${id}&amp;URL=Index123.asp" target="_blank">התחבר</a></td>
        <td data-th="מספר המחלקה">${id}</td>
        <td data-th="חטיבה"> חטיבה </td>
        <td data-th="שם המחלקה">${name} </td>
        <td data-th="התחברות"><a href="A_dep.asp?depId=${id}&amp;URL=Index123.asp">התחבר</a></td>
        <td data-th="הגדרות"><a title="הגדרות מחלקה" href="A_dep.asp?depId=${id}&amp;URL=m_manage.asp"></a></td>
    </tr>`;
const DEPARTMENTS_PAGE = `
    <table><tr><td><table>
        <tr><th></th><th>מספר</th><th>חטיבה</th><th>שם המחלקה</th><th>התחברות</th><th>הגדרות</th></tr>
        ${departmentRow('37', 'מחלקה  א')}${departmentRow('39', 'מחלקה ב')}
    </table></td></tr></table>`;

describe('the departments page', () => {
    afterEach(() => { document.body.innerHTML = ''; });

    it('lists the departments without pressing anything', async () => {
        document.body.innerHTML = DEPARTMENTS_PAGE;
        const click = vi.spyOn(HTMLElement.prototype, 'click').mockImplementation(() => {});
        expect((await load<Page>('page.js')).useDepartmentsPage(null))
            .toEqual([{ id: '37', name: 'מחלקה א' }, { id: '39', name: 'מחלקה ב' }]);
        await new Promise((resolve) => setTimeout(resolve, 5));
        expect(click).not.toHaveBeenCalled();
    });

    it("presses the chosen department's link, in the same tab", async () => {
        document.body.innerHTML = DEPARTMENTS_PAGE;
        const click = vi.spyOn(HTMLElement.prototype, 'click').mockImplementation(() => {});
        (await load<Page>('page.js')).useDepartmentsPage('37');
        await vi.waitFor(() => expect(click).toHaveBeenCalledTimes(1));
        const link = click.mock.contexts[0] as HTMLElement;
        expect(link).toHaveAttribute('href', 'A_dep.asp?depId=37&URL=Index123.asp');
        expect(link).not.toHaveAttribute('target');
    });

    it('finds none on the login page', async () => {
        document.body.innerHTML = '<table><tr><td>סיסמה</td><td><button>התחבר</button></td></tr></table>';
        expect((await load<Page>('page.js')).useDepartmentsPage(null)).toEqual([]);
    });
});

describe('extension/background.js', () => {
    const tabs = { create: vi.fn(), get: vi.fn(), remove: vi.fn(), update: vi.fn() };
    const executeScript = vi.fn();
    let background: Background;

    beforeEach(async () => {
        vi.useFakeTimers();
        vi.stubGlobal('chrome', {
            tabs, scripting: { executeScript },
            runtime: { onMessageExternal: { addListener: vi.fn() }, getManifest: () => ({ version: '1.0.0' }) },
        });
        tabs.create.mockResolvedValue({ id: 7 });
        tabs.get.mockResolvedValue({ status: 'complete' });
        tabs.remove.mockResolvedValue(undefined);
        tabs.update.mockResolvedValue(undefined);
        executeScript.mockResolvedValue([{ result: { found: true, html: 'PAGE' } }]);
        background = await load<Background>('background.js');
    });
    afterEach(() => {
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    const readWeek = async () => {
        const answer = background.handleMessage(READ, ORIGIN);
        await vi.advanceTimersByTimeAsync(80_000);
        return answer;
    };

    it('has the id the web client talks to', async () => {
        const { key } = Object.values(manifests)[0];
        const bytes = Uint8Array.from(atob(key), (char) => char.charCodeAt(0));
        const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
        const id = [...hash.slice(0, 16)]
            .flatMap((byte) => [byte >> 4, byte & 15])
            .map((nibble) => String.fromCharCode(97 + nibble)).join('');
        expect(id).toBe(MISHMAROT_EXTENSION_ID);
    });

    it('builds the link of a Sunday, and of nothing else', () => {
        expect(background.weekUrl('2026-11-01'))
            .toBe('https://s3.mishmarot.co.il/m_change.asp?bla=bla&sederBy=hagashot&ss=11/1/2026');
        for (const bad of ['2026-11-02', '2026-02-30', '11/1/2026', '2026-11-01&x=1', undefined, 5]) {
            expect(background.weekUrl(bad)).toBeNull();
        }
    });

    it('answers only AutoShift', async () => {
        for (const origin of ['https://evil.example', 'https://autoshift.co.il.evil.example', 'http://localhost.evil.example', undefined]) {
            expect(await background.handleMessage({ type: 'ping' }, { origin })).toEqual({ ok: false, code: 'forbidden' });
        }
        for (const origin of [ORIGIN.origin, 'http://localhost:5173']) {
            expect(await background.handleMessage({ type: 'ping' }, { origin })).toEqual({ ok: true, version: '1.0.0' });
        }
    });

    it('refuses an unknown message or week without opening a tab', async () => {
        expect(await background.handleMessage({ type: 'other' }, ORIGIN)).toEqual({ ok: false, code: 'bad_request' });
        expect(await background.handleMessage({ ...READ, weekStart: 'x' }, ORIGIN)).toEqual({ ok: false, code: 'bad_request' });
        expect(tabs.create).not.toHaveBeenCalled();
    });

    it('reads the week in a background tab and closes it', async () => {
        expect(await readWeek()).toEqual({ ok: true, html: 'PAGE', switchedBack: true });
        expect(tabs.create).toHaveBeenCalledWith({ url: background.weekUrl('2026-11-01'), active: false });
        expect(tabs.remove).toHaveBeenCalledWith(7);
    });

    it('waits out a check that reloads the page by itself', async () => {
        executeScript.mockResolvedValueOnce([{ result: { found: false, html: '' } }]);
        executeScript.mockRejectedValueOnce(new Error('navigating'));
        expect(await readWeek()).toEqual({ ok: true, html: 'PAGE', switchedBack: true });
    });

    it('shows the tab when the constraints page is not there', async () => {
        executeScript.mockResolvedValue([{ result: { found: false, html: '' } }]);
        expect(await readWeek()).toEqual({ ok: false, code: 'not_ready' });
        expect(tabs.update).toHaveBeenCalledWith(7, { active: true });
        expect(tabs.remove).not.toHaveBeenCalled();
    });

    it('opens the departments list when no department is connected', async () => {
        tabs.get.mockResolvedValue({
            status: 'complete', url: 'https://s3.mishmarot.co.il/a_index123.asp?D=1&return=&hativa=1',
        });
        expect(await readWeek()).toEqual({ ok: false, code: 'no_department' });
        expect(tabs.update).toHaveBeenCalledWith(7, { active: true, url: 'https://s3.mishmarot.co.il/a_dep.asp' });
        expect(tabs.remove).not.toHaveBeenCalled();
    });

    it('gives up on a page that never loads', async () => {
        tabs.get.mockResolvedValue({ status: 'loading' });
        executeScript.mockResolvedValue([{ result: { found: false, html: '' } }]);
        expect(await readWeek()).toEqual({ ok: false, code: 'timeout' });
        expect(tabs.remove).toHaveBeenCalledWith(7);
    });

    it('says when the tab was closed', async () => {
        tabs.get.mockRejectedValue(new Error('No tab with id'));
        expect(await readWeek()).toEqual({ ok: false, code: 'tab_closed' });
    });

    // A small Mishmarot: which department is connected, and what each address shows then
    describe('with a chosen department', () => {
        const LIST = 'https://s3.mishmarot.co.il/a_dep.asp';
        const HOME = 'https://s3.mishmarot.co.il/Index123.asp';
        let connected: string;
        let url: string;
        let connects: string[];

        const go = (target: string) => {
            url = target.includes('m_change') && !connected ? 'https://s3.mishmarot.co.il/a_index123.asp?D=1' : target;
        };
        const start = (department: string) => {
            connected = department;
            connects = [];
            tabs.create.mockImplementation(async (options: { url: string }) => { go(options.url); return { id: 7 }; });
            tabs.update.mockImplementation(async (_id: number, change: { url?: string }) => { if (change.url) go(change.url); });
            tabs.get.mockImplementation(async () => ({ status: 'complete', url }));
            executeScript.mockImplementation(async ({ func, args }: { func: { name: string }; args: (string | null)[] }) => {
                if (func.name === 'readConstraintsPage') {
                    return [{ result: { found: url.includes('m_change'), html: `WEEK ${connected}`, departmentId: connected } }];
                }
                if (url !== LIST) return [{ result: [] }];
                if (args[0]) {
                    connected = args[0];
                    connects.push(args[0]);
                    url = HOME;
                }
                return [{ result: [{ id: '37', name: 'א' }, { id: '39', name: 'ב' }] }];
            });
        };
        const ask = async (message: object) => {
            const answer = background.handleMessage(message, ORIGIN);
            await vi.advanceTimersByTimeAsync(80_000);
            return answer;
        };

        it('reads right away when it is the connected one', async () => {
            start('37');
            expect(await ask({ ...READ, departmentId: '37' })).toEqual({ ok: true, html: 'WEEK 37', switchedBack: true });
            expect(connects).toEqual([]);
        });

        it('connects when none is connected', async () => {
            start('');
            expect(await ask({ ...READ, departmentId: '39' })).toEqual({ ok: true, html: 'WEEK 39', switchedBack: true });
            expect(connects).toEqual(['39']);
            expect(tabs.remove).toHaveBeenCalledWith(7);
        });

        it('switches from another department, and back', async () => {
            start('37');
            expect(await ask({ ...READ, departmentId: '39' })).toEqual({ ok: true, html: 'WEEK 39', switchedBack: true });
            expect(connects).toEqual(['39', '37']);
        });

        it('says when it could not switch back', async () => {
            start('12');  // Not in the list
            expect(await ask({ ...READ, departmentId: '39' })).toEqual({ ok: true, html: 'WEEK 39', switchedBack: false });
        });

        it('refuses a department outside the list', async () => {
            start('37');
            expect(await ask({ ...READ, departmentId: '50' })).toEqual({ ok: false, code: 'department_not_found' });
            expect(connects).toEqual([]);
        });

        it('never returns the week of another department', async () => {
            start('37');
            const answer = executeScript.getMockImplementation()!;
            executeScript.mockImplementation(async (injection) => {
                const [output] = await answer(injection);
                connected = '37';  // Pressing the link changes nothing
                return [output];
            });
            expect(await ask({ ...READ, departmentId: '39' })).toEqual({ ok: false, code: 'wrong_department' });
        });

        it('switches back also when reading the chosen department fails', async () => {
            start('37');
            const answer = executeScript.getMockImplementation()!;
            const failFor39 = async (injection: { func: { name: string } }) =>
                injection.func.name === 'readConstraintsPage' && connected === '39'
                    ? [{ result: { found: false, html: '' } }] : answer(injection);
            executeScript.mockImplementation(failFor39);
            expect(await ask({ ...READ, departmentId: '39' })).toEqual({ ok: false, code: 'not_ready' });
            expect(connects).toEqual(['39', '37']);

            start('12');  // Not in the list, so there is no way back
            executeScript.mockImplementation(failFor39);
            expect(await ask({ ...READ, departmentId: '39' })).toEqual({ ok: false, code: 'left_switched' });
        });

        it('lists the departments', async () => {
            start('');
            expect(await ask({ type: 'list_departments' }))
                .toEqual({ ok: true, departments: [{ id: '37', name: 'א' }, { id: '39', name: 'ב' }] });
            expect(tabs.remove).toHaveBeenCalledWith(7);
        });

        it('opens the list again when Mishmarot first answers with the management home', async () => {
            start('');
            const redirectOnce = () => { url = 'https://s3.mishmarot.co.il/a_index123.asp?D=1&return=&hativa=1'; };
            tabs.create.mockImplementation(async () => { redirectOnce(); return { id: 7 }; });
            expect(await ask({ type: 'list_departments' })).toMatchObject({ ok: true });
            expect(tabs.update).toHaveBeenCalledTimes(1);

            // Always answered so: asked only once more
            tabs.update.mockClear();
            tabs.update.mockImplementation(async () => redirectOnce());
            expect(await ask({ type: 'list_departments' })).toEqual({ ok: false, code: 'not_ready' });
            expect(tabs.update).toHaveBeenCalledTimes(1);
        });

        it('reads the list while the page is still loading', async () => {
            start('');
            tabs.get.mockImplementation(async () => ({ status: 'loading', url }));
            expect(await ask({ type: 'list_departments' })).toMatchObject({ ok: true });
        });

        it('tells a list it cannot read from a missing sign-in, and closes the tab', async () => {
            start('');
            executeScript.mockResolvedValue([{ result: [] }]);
            expect(await ask({ type: 'list_departments' })).toEqual({ ok: false, code: 'unreadable_list' });
            tabs.get.mockResolvedValue({ status: 'complete', url: 'https://s3.mishmarot.co.il/login.asp' });
            expect(await ask({ type: 'list_departments' })).toEqual({ ok: false, code: 'not_ready' });
            expect(tabs.remove).toHaveBeenCalledTimes(2);
            expect(tabs.update).not.toHaveBeenCalled();
        });

        it('gives up on a tab that never answers', async () => {
            start('');
            executeScript.mockReturnValue(new Promise(() => {}));
            expect(await ask({ type: 'list_departments' })).toMatchObject({ ok: false });
        });

        it('refuses an id that is not a number', async () => {
            expect(await background.handleMessage({ ...READ, departmentId: '37&x' }, ORIGIN)).toEqual({ ok: false, code: 'bad_request' });
        });
    });
});
