import { fireEvent, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { importConstraintsFromHtml } from '@/api/constraints';
import { getExternalAccounts } from '@/api/externalAccounts';
import {
    type ExtensionFailure, MishmarotExtensionError, isExtensionInstalled, listMishmarotDepartments, readMishmarotWeek, supportsExtension,
} from '@/lib/mishmarotExtension';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { ImportConstraintsResult } from '@/types';
import ImportConstraintsModal from './ImportConstraintsModal';

vi.mock('@/api/constraints', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraints')>()),
    importConstraintsFromHtml: vi.fn(),
}));
vi.mock('@/api/externalAccounts');
vi.mock('@/lib/mishmarotExtension', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/lib/mishmarotExtension')>()),
    supportsExtension: vi.fn(),
    isExtensionInstalled: vi.fn(),
    listMishmarotDepartments: vi.fn(),
    readMishmarotWeek: vi.fn(),
}));

const CLEAN: ImportConstraintsResult = {
    status: 'success', source: 'mishmarot', processed_employees_count: 3, imported_notes_count: 0,
    missing_employees: [], no_constraints_employees: [], department: 'אבטחה', unrecognized_cells: 0,
};

/** Opens the modal on the Mishmarot tab. */
const renderPanel = async () => {
    const onClose = vi.fn();
    const rendered = renderWithProviders(<ImportConstraintsModal locationId={5} onClose={onClose} />);
    await rendered.user.click(screen.getByRole('tab', { name: 'סנכרון מ-Mishmarot' }));
    return { ...rendered, onClose };
};

const syncNow = async (user: Awaited<ReturnType<typeof renderPanel>>['user'], week = '2026-11-01') => {
    await waitFor(() => expect(screen.getByLabelText('תאריך תחילת שבוע (ראשון)')).toBeEnabled());
    fireEvent.change(screen.getByLabelText('תאריך תחילת שבוע (ראשון)'), { target: { value: week } });
    await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));
};

describe('MishmarotSyncPanel', () => {
    beforeEach(() => {
        localStorage.clear();
        vi.mocked(listMishmarotDepartments).mockResolvedValue([{ id: '37', name: 'מודיעין' }]);
        vi.mocked(getExternalAccounts).mockResolvedValue([]);
        vi.mocked(supportsExtension).mockReturnValue(true);
        vi.mocked(isExtensionInstalled).mockResolvedValue(true);
        vi.mocked(readMishmarotWeek).mockResolvedValue({ html: '<html>week</html>', switchedBack: true });
        vi.mocked(importConstraintsFromHtml).mockResolvedValue(CLEAN);
    });

    it('imports the page the extension read, reports it and closes', async () => {
        const { user, onClose } = await renderPanel();
        // A Wednesday: the week is its Sunday's
        await syncNow(user, '2026-11-04');

        await waitFor(() => expect(onClose).toHaveBeenCalled());
        expect(readMishmarotWeek).toHaveBeenCalledWith('2026-11-01', '37');
        expect(importConstraintsFromHtml).toHaveBeenCalledWith(expect.any(File), 'mishmarot', '2026-11-01', 5);
        expect(vi.mocked(importConstraintsFromHtml).mock.calls[0][0].name).toBe('mishmarot.html');
        expect(notify.success).toHaveBeenCalledWith('האילוצים סונכרנו מ-Mishmarot', expect.stringContaining('אבטחה'));
    });

    it('asks for the extension, and looks for it again', async () => {
        vi.mocked(isExtensionInstalled).mockResolvedValueOnce(false);
        const { user } = await renderPanel();

        expect(await screen.findByText('נדרש התוסף של AutoShift לדפדפן')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'בדוק שוב' }));
        expect(await screen.findByRole('button', { name: 'סנכרן עכשיו' })).toBeInTheDocument();
    });

    it('points other browsers to the file upload', async () => {
        vi.mocked(supportsExtension).mockReturnValue(false);
        await renderPanel();

        expect(screen.getByText('הסנכרון זמין רק ב-Chrome או ב-Edge במחשב')).toBeInTheDocument();
        expect(isExtensionInstalled).not.toHaveBeenCalled();
    });

    it.each<[ExtensionFailure, RegExp]>([
        ['not_ready', /ודא שאתה מחובר ל-Mishmarot/],
        ['no_department', /לא נבחרה מחלקה/],
        ['not_installed', /התוסף לא מגיב/],
        ['outdated', /גרסת התוסף ישנה/],
        ['unreadable_list', /לא זוהתה בו רשימת מחלקות/],
        ['department_not_found', /לא נמצאת ברשימת המחלקות/],
        ['wrong_department', /מחלקה אחרת/],
        ['left_switched', /נשאר מחובר למחלקה אחרת/],
        ['tab_closed', /נסגרה לפני שהקריאה הסתיימה/],
        ['timeout', /לא הגיב בזמן/],
        ['failed', /לא ניתן היה לקרוא/],
    ])('explains the failure %s and imports nothing', async (reason, message) => {
        vi.mocked(readMishmarotWeek).mockRejectedValue(new MishmarotExtensionError(reason));
        const { user, onClose } = await renderPanel();
        await syncNow(user);

        expect(await screen.findByRole('alert')).toHaveTextContent(message);
        expect(importConstraintsFromHtml).not.toHaveBeenCalled();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('explains a week the server refused', async () => {
        vi.mocked(importConstraintsFromHtml).mockRejectedValue(apiError(400, 'import_week_mismatch', { page_week: '2026-11-08' }));
        const { user } = await renderPanel();
        await syncNow(user);
        expect(await screen.findByRole('alert')).toHaveTextContent('8.11.2026');
    });

    it('asks for the department once, and remembers it for the location', async () => {
        vi.mocked(listMishmarotDepartments).mockResolvedValue([{ id: '37', name: 'מודיעין' }, { id: '39', name: 'ציפורית' }]);
        const first = await renderPanel();
        await syncNow(first.user);
        expect(await screen.findByRole('alert')).toHaveTextContent('יש לבחור מחלקה');
        expect(readMishmarotWeek).not.toHaveBeenCalled();

        await first.user.selectOptions(screen.getByLabelText('מחלקה ב-Mishmarot'), 'ציפורית');
        await syncNow(first.user);
        await waitFor(() => expect(first.onClose).toHaveBeenCalled());
        expect(readMishmarotWeek).toHaveBeenCalledWith('2026-11-01', '39');
        first.unmount();

        const second = await renderPanel();
        expect(await screen.findByLabelText('מחלקה ב-Mishmarot')).toHaveValue('39');
        expect(listMishmarotDepartments).toHaveBeenCalledTimes(1);

        await second.user.click(screen.getByRole('button', { name: 'רענן את רשימת המחלקות' }));
        await waitFor(() => expect(listMishmarotDepartments).toHaveBeenCalledTimes(2));
    });

    it('syncs the connected department when the list cannot be read', async () => {
        vi.mocked(listMishmarotDepartments).mockRejectedValue(new MishmarotExtensionError('not_ready'));
        const { user, onClose } = await renderPanel();
        expect(await screen.findByText('טעינת המחלקות מ-Mishmarot נכשלה')).toBeInTheDocument();
        await syncNow(user);
        await waitFor(() => expect(onClose).toHaveBeenCalled());
        expect(readMishmarotWeek).toHaveBeenCalledWith('2026-11-01', null);
    });

    it('loads a failed list again only when asked', async () => {
        vi.mocked(listMishmarotDepartments).mockRejectedValueOnce(new MishmarotExtensionError('not_ready'));
        const { user } = await renderPanel();
        expect(await screen.findByText(/רשימת המחלקות לא נפתחה/)).toBeInTheDocument();

        await user.click(screen.getByRole('tab', { name: 'העלאת קובץ' }));
        await user.click(screen.getByRole('tab', { name: 'סנכרון מ-Mishmarot' }));
        expect(await screen.findByText(/רשימת המחלקות לא נפתחה/)).toBeInTheDocument();
        expect(listMishmarotDepartments).toHaveBeenCalledTimes(1);

        await user.click(screen.getByRole('button', { name: 'נסה שוב' }));
        expect(await screen.findByLabelText('מחלקה ב-Mishmarot')).toHaveValue('37');
        expect(listMishmarotDepartments).toHaveBeenCalledTimes(2);
    });

    it('does not load a failed list again when the user comes back to the tab', async () => {
        vi.mocked(listMishmarotDepartments).mockRejectedValue(new MishmarotExtensionError('not_ready'));
        await renderPanel();
        expect(await screen.findByText('טעינת המחלקות מ-Mishmarot נכשלה')).toBeInTheDocument();

        fireEvent(window, new Event('visibilitychange'));
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(listMishmarotDepartments).toHaveBeenCalledTimes(1);
    });

    it('warns when Mishmarot was left on the synced department', async () => {
        vi.mocked(readMishmarotWeek).mockResolvedValue({ html: 'x', switchedBack: false });
        const { user } = await renderPanel();
        await syncNow(user);
        await waitFor(() => expect(notify.warning).toHaveBeenCalled());
    });

    it('needs a week', async () => {
        const { user } = await renderPanel();
        await syncNow(user, '');
        expect(await screen.findByRole('alert')).toHaveTextContent('יש לבחור את תאריך תחילת השבוע.');
        expect(readMishmarotWeek).not.toHaveBeenCalled();
    });

    it('warns about marks it did not understand, and names the department', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({ ...CLEAN, unrecognized_cells: 2 });
        const { user, onClose } = await renderPanel();
        await syncNow(user);

        expect(await screen.findByText('2 סימונים לא זוהו ולא יובאו')).toBeInTheDocument();
        expect(screen.getByText('אבטחה')).toBeInTheDocument();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('suggests checking the department when nobody was found', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({ ...CLEAN, processed_employees_count: 0 });
        const { user } = await renderPanel();
        await syncNow(user);
        expect(await screen.findByText(/ודא שבחרת את המחלקה הנכונה/)).toBeInTheDocument();
    });
});
