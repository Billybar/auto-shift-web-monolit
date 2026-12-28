import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
    type ExtensionFailure, type MishmarotBoard, MishmarotExtensionError, fillMishmarotBoard, isExtensionInstalled,
    listMishmarotDepartments, readMishmarotBoard, supportsExtension,
} from '@/lib/mishmarotExtension';
import { notify } from '@/lib/notify';
import { testEmployee, testPosition, testShift } from '@/test/fixtures';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { Assignment } from '@/types';
import ExportToMishmarotModal from './ExportToMishmarotModal';

vi.mock('@/lib/mishmarotExtension', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/lib/mishmarotExtension')>()),
    supportsExtension: vi.fn(),
    isExtensionInstalled: vi.fn(),
    listMishmarotDepartments: vi.fn(),
    readMishmarotBoard: vi.fn(),
    fillMishmarotBoard: vi.fn(),
}));

const WEEK = '2026-11-01';
const MORNING = testShift(1, { name: 'בוקר', start_time: '06:45', end_time: '15:00' });
const EMPLOYEES = [
    testEmployee(1, { mishmarot_id: '0101' }), testEmployee(2, { mishmarot_id: '102' }), testEmployee(3),
];
const works = (employee_id: number, extra: Partial<Assignment> = {}): Assignment =>
    ({ employee_id, shift_id: 1, position_id: 1, date: WEEK, ...extra });

const boardWith = (places: (string | null)[], extra: Partial<MishmarotBoard> = {}, names = ['מאבטח בוקר']): MishmarotBoard => ({
    groupId: '1', savesByItself: false, employees: ['0101', '102', '900'],
    rows: names.map((name, i) => ({ shiftId: String(877 + i), name, days: [{ date: WEEK, start: '06:45', end: '15:00', places }] })),
    ...extra,
});

const READ = 'קרא את הסידור מ-Mishmarot';
const FILL = 'מלא ב-Mishmarot';

const renderModal = (assignments: Assignment[] = [works(1)]) => {
    const onClose = vi.fn();
    const rendered = renderWithProviders(
        <ExportToMishmarotModal
            locationId={4} weekStart={WEEK} shifts={[MORNING]} positions={[testPosition(1, { name: 'מאבטח' })]}
            employees={EMPLOYEES} assignments={assignments} onClose={onClose}
        />,
    );
    const readBoard = async () => {
        await waitFor(() => expect(screen.getByRole('button', { name: READ })).toBeEnabled());
        await rendered.user.click(screen.getByRole('button', { name: READ }));
    };
    return { ...rendered, onClose, readBoard };
};

describe('ExportToMishmarotModal', () => {
    beforeEach(() => {
        localStorage.clear();
        vi.mocked(supportsExtension).mockReturnValue(true);
        vi.mocked(isExtensionInstalled).mockResolvedValue(true);
        vi.mocked(listMishmarotDepartments).mockResolvedValue([{ id: '37', name: 'מודיעין' }]);
        vi.mocked(readMishmarotBoard).mockResolvedValue({ board: boardWith([null]), switchedBack: true });
        vi.mocked(fillMishmarotBoard).mockResolvedValue([{ status: 'added' }]);
    });

    it('shows what will be added, fills it, and says that nothing is saved yet', async () => {
        const { user, readBoard } = renderModal();
        await readBoard();
        expect(readMishmarotBoard).toHaveBeenCalledWith(WEEK, '37', null);

        const list = await screen.findByRole('region', { name: 'יתווספו ב-Mishmarot' });
        expect(within(list).getByText(/עובד 1 · .* · בוקר/)).toBeInTheDocument();
        expect(fillMishmarotBoard).not.toHaveBeenCalled();

        await user.click(screen.getByRole('button', { name: FILL }));
        expect(await screen.findByText('1 שיבוצים מולאו ב-Mishmarot, ועדיין לא נשמרו')).toBeInTheDocument();
        expect(fillMishmarotBoard).toHaveBeenCalledWith(WEEK, '37', '1',
            [{ shiftId: '877', date: WEEK, employeeId: '0101', knownShiftIds: ['877'] }]);
    });

    it('explains who is not exported, and who is only in Mishmarot', async () => {
        vi.mocked(readMishmarotBoard).mockResolvedValue({ board: boardWith(['900', '102']), switchedBack: true });
        const { readBoard } = renderModal([works(1), works(2), works(3)]);
        await readBoard();

        expect(await screen.findByText('2 שיבוצים לא ייוצאו')).toBeInTheDocument();
        expect(screen.getByText(/עובד 1 · .*אין מקום פנוי/)).toBeInTheDocument();
        expect(screen.getByText(/עובד 3 · .*אין מזהה Mishmarot/)).toBeInTheDocument();
        expect(screen.getByText(/עובד מס' 900 ב-Mishmarot/)).toBeInTheDocument();
        expect(screen.getByText('כבר קיימים: 1')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: FILL })).toBeDisabled();
    });

    it('asks for the rows once when the names differ', async () => {
        vi.mocked(readMishmarotBoard).mockResolvedValue({ board: boardWith([null], {}, ['מאבטח', 'סייר']), switchedBack: true });
        const { user, readBoard, unmount } = renderModal();
        await readBoard();
        const group = await screen.findByRole('group', { name: /בוקר · מאבטח/ });
        // Both have the hours, so both are suggested
        expect(within(group).getByLabelText(/^מאבטח/)).toBeChecked();
        await user.click(within(group).getByLabelText(/^מאבטח/));
        await user.click(screen.getByRole('button', { name: 'שמירה והמשך' }));
        await user.click(await screen.findByRole('button', { name: FILL }));
        await waitFor(() => expect(fillMishmarotBoard).toHaveBeenCalled());
        expect(vi.mocked(fillMishmarotBoard).mock.calls[0][3][0].shiftId).toBe('878');
        unmount();

        const again = renderModal();
        await again.readBoard();
        expect(await screen.findByRole('button', { name: FILL })).toBeEnabled();
        // Changing the choice, or giving up on that
        await again.user.click(screen.getByRole('button', { name: 'עריכת שיוך השורות' }));
        expect(screen.getByLabelText(/^סייר/)).toBeChecked();
        await again.user.click(screen.getByRole('button', { name: 'חזרה' }));
        expect(screen.getByRole('button', { name: FILL })).toBeInTheDocument();
    });

    it('asks which employee group to export to', async () => {
        vi.mocked(readMishmarotBoard).mockResolvedValueOnce({ groups: [{ id: '1', name: 'א' }, { id: '2', name: 'ב' }], switchedBack: true });
        const { user, readBoard } = renderModal();
        await readBoard();
        await user.click(await screen.findByRole('button', { name: 'ב' }));
        expect(await screen.findByRole('button', { name: FILL })).toBeInTheDocument();
        expect(readMishmarotBoard).toHaveBeenLastCalledWith(WEEK, '37', '2');
    });

    it('needs a department, and reads again after it changes', async () => {
        vi.mocked(listMishmarotDepartments).mockResolvedValue([{ id: '37', name: 'מודיעין' }, { id: '39', name: 'ציפורית' }]);
        const { user, readBoard } = renderModal();
        const picker = await screen.findByLabelText('מחלקה ב-Mishmarot');
        await waitFor(() => expect(picker).toBeEnabled());
        expect(screen.getByRole('button', { name: READ })).toBeDisabled();
        await user.selectOptions(picker, 'ציפורית');
        await readBoard();
        await screen.findByRole('button', { name: FILL });
        expect(readMishmarotBoard).toHaveBeenCalledWith(WEEK, '39', null);
    });

    it.each<[ExtensionFailure, RegExp]>([
        ['not_ready', /ודא שאתה מחובר/], ['no_board', /לא נפתח ב-Mishmarot/], ['board_locked', /מישהו אחר עורך/],
        ['unsupported_board', /מסך סידור מסוג אחר/], ['wrong_board', /שבוע אחר/], ['outdated', /גרסת התוסף ישנה/],
    ])('explains the failed reading %s', async (reason, message) => {
        vi.mocked(readMishmarotBoard).mockRejectedValue(new MishmarotExtensionError(reason));
        const { readBoard } = renderModal();
        await readBoard();
        expect(await screen.findByRole('alert')).toHaveTextContent(message);
        expect(screen.getByRole('button', { name: READ })).toBeEnabled();
    });

    it('does not fill a board that saves itself', async () => {
        vi.mocked(readMishmarotBoard).mockResolvedValue({ board: boardWith([null], { savesByItself: true }), switchedBack: true });
        const { readBoard } = renderModal();
        await readBoard();
        expect(await screen.findByText('ב-Mishmarot פועלת שמירה אוטומטית')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: FILL })).toBeDisabled();
    });

    it('keeps the preview when the filling fails', async () => {
        vi.mocked(fillMishmarotBoard).mockRejectedValue(new MishmarotExtensionError('autosave_on'));
        const { user, readBoard } = renderModal();
        await readBoard();
        await user.click(await screen.findByRole('button', { name: FILL }));
        expect(await screen.findByText('מילוי הסידור נכשל')).toBeInTheDocument();
        expect(screen.getByText(/שום דבר לא נשמר/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: FILL })).toBeEnabled();
    });

    it("lists what Mishmarot didn't take, what it said, and the hours to set there", async () => {
        vi.mocked(readMishmarotBoard).mockResolvedValue({ board: boardWith([null, null]), switchedBack: true });
        vi.mocked(fillMishmarotBoard).mockResolvedValue([
            { status: 'added', message: '7 ימים ברצף' }, { status: 'refused', message: 'לא מקושר' },
        ]);
        const { user, readBoard } = renderModal([works(1, { start_time: '08:00' }), works(2)]);
        await readBoard();
        await user.click(await screen.findByRole('button', { name: FILL }));

        expect(await screen.findByText(/עובד 1 · .*7 ימים ברצף/)).toBeInTheDocument();
        expect(screen.getByText(/עובד 2 · .*Mishmarot לא קיבל את השיבוץ: לא מקושר/)).toBeInTheDocument();
        expect(screen.getByText(/עובד 1 · .*08:00–15:00/)).toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'קרא שוב מ-Mishmarot' }));
        expect(await screen.findByRole('button', { name: FILL })).toBeInTheDocument();
        expect(readMishmarotBoard).toHaveBeenLastCalledWith(WEEK, '37', '1');
    });

    it('warns when Mishmarot was left on this department', async () => {
        vi.mocked(readMishmarotBoard).mockResolvedValue({ board: boardWith([null]), switchedBack: false });
        const { readBoard } = renderModal();
        await readBoard();
        await waitFor(() => expect(notify.warning).toHaveBeenCalled());
    });

    it('needs a browser that can have the extension', () => {
        vi.mocked(supportsExtension).mockReturnValue(false);
        renderModal();
        expect(screen.getByText(/זמין רק ב-Chrome או ב-Edge/)).toBeInTheDocument();
    });
});
