import { afterEach, describe, expect, it, vi } from 'vitest';

import {
    MISHMAROT_EXTENSION_ID, fillMishmarotBoard, isExtensionInstalled, listMishmarotDepartments, readMishmarotBoard,
    readMishmarotWeek, supportsExtension,
} from './mishmarotExtension';

const WEEK = '2026-11-01';

/** An installed extension that gives this answer; undefined with `lastError` is one Chrome can't reach. */
const stubExtension = (answer?: unknown, lastError?: { message: string }) => {
    const sendMessage = vi.fn((_id: string, _message: unknown, callback: (answer?: unknown) => void) => callback(answer));
    vi.stubGlobal('chrome', { runtime: { sendMessage, lastError } });
    return sendMessage;
};

describe('mishmarotExtension', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.useRealTimers();
    });

    it('runs on desktop Chrome and Edge only', () => {
        const chrome = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/143.0.0.0 Safari/537.36';
        expect(supportsExtension(chrome)).toBe(true);
        expect(supportsExtension(`${chrome} Edg/143.0.0.0`)).toBe(true);
        expect(supportsExtension('Mozilla/5.0 (Linux; Android 16) Chrome/143.0.0.0 Mobile Safari/537.36')).toBe(false);
        expect(supportsExtension('Mozilla/5.0 (Windows NT 10.0; rv:146.0) Gecko/20100101 Firefox/146.0')).toBe(false);
    });

    it('finds the installed extension', async () => {
        const sendMessage = stubExtension({ ok: true, version: '1.0.0' });
        expect(await isExtensionInstalled()).toBe(true);
        expect(sendMessage).toHaveBeenCalledWith(MISHMAROT_EXTENSION_ID, { type: 'ping' }, expect.any(Function));
    });

    it('is not installed without chrome.runtime, or when nothing answers', async () => {
        expect(await isExtensionInstalled()).toBe(false);
        stubExtension(undefined, { message: 'Could not establish connection.' });
        expect(await isExtensionInstalled()).toBe(false);
    });

    it('returns the page of the week', async () => {
        const sendMessage = stubExtension({ ok: true, html: '<html></html>' });
        expect(await readMishmarotWeek(WEEK, null)).toEqual({ html: '<html></html>', switchedBack: true });
        expect(sendMessage.mock.calls[0][1]).toEqual({ type: 'read_week', weekStart: WEEK });
    });

    it('asks for the chosen department, and says when Mishmarot was left on it', async () => {
        const sendMessage = stubExtension({ ok: true, html: 'x', switchedBack: false });
        expect(await readMishmarotWeek(WEEK, '37')).toEqual({ html: 'x', switchedBack: false });
        expect(sendMessage.mock.calls[0][1]).toEqual({ type: 'read_week', weekStart: WEEK, departmentId: '37' });
    });

    it('lists the departments', async () => {
        const departments = [{ id: '37', name: 'א' }];
        stubExtension({ ok: true, departments });
        expect(await listMishmarotDepartments()).toEqual(departments);
        stubExtension({ ok: false, code: 'bad_request' });
        await expect(listMishmarotDepartments()).rejects.toMatchObject({ reason: 'outdated' });
    });

    it('reads the board, or the groups to choose from', async () => {
        const board = { groupId: '1', savesByItself: false, rows: [], employees: [] };
        const sendMessage = stubExtension({ ok: true, board, switchedBack: true });
        expect(await readMishmarotBoard(WEEK, '37', '1')).toEqual({ board, switchedBack: true });
        expect(sendMessage.mock.calls[0][1]).toEqual({ type: 'read_board', weekStart: WEEK, departmentId: '37', groupId: '1' });

        const groups = [{ id: '1', name: 'א' }, { id: '2', name: 'ב' }];
        const next = stubExtension({ ok: true, groups, switchedBack: false });
        expect(await readMishmarotBoard(WEEK, null, null)).toEqual({ groups, switchedBack: false });
        expect(next.mock.calls[0][1]).toEqual({ type: 'read_board', weekStart: WEEK });
    });

    it('fills the board, with a result per placement', async () => {
        const placements = [{ shiftId: '877', date: WEEK, employeeId: '0101', knownShiftIds: ['877'] }];
        const sendMessage = stubExtension({ ok: true, results: [{ status: 'added' }] });
        expect(await fillMishmarotBoard(WEEK, '37', '1', placements)).toEqual([{ status: 'added' }]);
        expect(sendMessage.mock.calls[0][1])
            .toEqual({ type: 'fill_board', weekStart: WEEK, departmentId: '37', groupId: '1', placements });

        stubExtension({ ok: true, results: [] });
        await expect(fillMishmarotBoard(WEEK, '37', '1', placements)).rejects.toMatchObject({ reason: 'failed' });
        stubExtension({ ok: false, code: 'autosave_on' });
        await expect(fillMishmarotBoard(WEEK, '37', '1', placements)).rejects.toMatchObject({ reason: 'autosave_on' });
    });

    it('takes a version that does not know the board for an old one', async () => {
        stubExtension({ ok: false, code: 'bad_request' });
        await expect(readMishmarotBoard(WEEK, null, null)).rejects.toMatchObject({ reason: 'outdated' });
    });

    it.each([
        [{ ok: false, code: 'not_ready' }, 'not_ready'],
        [{ ok: false, code: 'no_department' }, 'no_department'],
        [{ ok: false, code: 'wrong_department' }, 'wrong_department'],
        [{ ok: false, code: 'timeout' }, 'timeout'],
        [{ ok: false, code: 'forbidden' }, 'failed'],
        [{ ok: true }, 'failed'],
        [undefined, 'not_installed'],
    ])('answer %j fails with %s', async (answer, reason) => {
        stubExtension(answer);
        await expect(readMishmarotWeek(WEEK, null)).rejects.toMatchObject({ reason });
    });

    it('gives up on an extension that never answers', async () => {
        vi.useFakeTimers();
        vi.stubGlobal('chrome', { runtime: { sendMessage: vi.fn() } });
        const failure = expect(readMishmarotWeek(WEEK, null)).rejects.toMatchObject({ reason: 'timeout' });
        await vi.advanceTimersByTimeAsync(90_000);
        await failure;
    });
});
