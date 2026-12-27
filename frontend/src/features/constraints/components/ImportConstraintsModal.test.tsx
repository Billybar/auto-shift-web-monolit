import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { importConstraintsFromHtml } from '@/api/constraints';
import { getExternalAccounts, getYalamUnits } from '@/api/externalAccounts';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { ExternalAccount, ImportConstraintsResult } from '@/types';
import ImportConstraintsModal from './ImportConstraintsModal';

vi.mock('@/api/constraints', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraints')>()),
    importConstraintsFromHtml: vi.fn(),
}));
// The sync tab (its own tests: YalamSyncPanel.test.tsx) loads the saved login on opening
vi.mock('@/api/externalAccounts');

const WEEK = '2026-11-01';
const CLEAN: ImportConstraintsResult = {
    status: 'success', source: 'mishmarot', processed_employees_count: 3, imported_notes_count: 2, missing_employees: [], no_constraints_employees: [], department: null, unrecognized_cells: 0,
};

const htmlFile = () => new File(['<html></html>'], 'x.html', { type: 'text/html' });

/** Opens the modal on its file upload tab. */
const renderModal = async () => {
    const onClose = vi.fn();
    const rendered = renderWithProviders(<ImportConstraintsModal locationId={5} onClose={onClose} />);
    await rendered.user.click(screen.getByRole('tab', { name: 'העלאת קובץ' }));
    return { ...rendered, onClose };
};

/** Picks Mishmarot, the week and an HTML file, then imports. */
const importFile = async (user: Awaited<ReturnType<typeof renderModal>>['user']) => {
    const file = htmlFile();
    await user.selectOptions(screen.getByLabelText('מקור הנתונים'), 'mishmarot');
    fireEvent.change(screen.getByLabelText('תאריך תחילת שבוע (ראשון)'), { target: { value: WEEK } });
    await user.upload(screen.getByLabelText('קובץ HTML'), file);
    await user.click(screen.getByRole('button', { name: 'ייבא עכשיו' }));
    return file;
};

describe('ImportConstraintsModal', () => {
    beforeEach(() => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue(CLEAN);
        vi.mocked(getExternalAccounts).mockResolvedValue([]);
    });

    it('opens on the sync from Yalam', async () => {
        renderWithProviders(<ImportConstraintsModal locationId={5} onClose={vi.fn()} />);

        expect(screen.getByRole('tab', { name: 'סנכרון מ-Yalam' })).toHaveAttribute('aria-selected', 'true');
        expect(await screen.findByLabelText('שם משתמש ב-Yalam')).toBeInTheDocument();
        expect(screen.getByRole('tabpanel', { name: 'סנכרון מ-Yalam' })).toBeInTheDocument();
    });

    it("doesn't sign in to Yalam while the file upload tab is shown", async () => {
        // The saved login arrives only after the user moved to the file tab
        let answerAccounts: (accounts: ExternalAccount[]) => void = () => {};
        vi.mocked(getExternalAccounts).mockReturnValue(new Promise(resolve => { answerAccounts = resolve; }));
        await renderModal();

        answerAccounts([{ source: 'yalam', username: 'sched1', last_synced_at: null }]);

        await waitFor(() => expect(getExternalAccounts).toHaveBeenCalledTimes(1));
        await new Promise(resolve => setTimeout(resolve, 0));
        expect(getYalamUnits).not.toHaveBeenCalled();
    });

    it('needs a file before it can import', async () => {
        await renderModal();

        expect(screen.getByRole('dialog', { name: 'ייבוא אילוצים ממערכת חיצונית' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'ייבא עכשיו' })).toBeDisabled();
    });

    it('refuses a file that is not an HTML export', async () => {
        await renderModal();

        // The input's accept would hide this file from userEvent's upload
        fireEvent.change(screen.getByLabelText('קובץ HTML'), { target: { files: [new File(['x'], 'x.txt')] } });

        expect(screen.getByText('יש לבחור קובץ HTML (סיומת ‎.html או ‎.htm).')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'ייבא עכשיו' })).toBeDisabled();
    });

    it('shows the picked file', async () => {
        const { user } = await renderModal();

        await user.upload(screen.getByLabelText('קובץ HTML'), htmlFile());

        expect(screen.getByText('קובץ נבחר: x.html')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'ייבא עכשיו' })).toBeEnabled();
    });

    it('imports the week, reports it and closes', async () => {
        const { user, onClose } = await renderModal();

        const file = await importFile(user);

        await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
        expect(importConstraintsFromHtml).toHaveBeenCalledWith(file, 'mishmarot', WEEK, 5);
        expect(notify.success).toHaveBeenCalledWith('האילוצים יובאו מ-Mishmarot', 'עודכנו אילוצים עבור 3 עובדים ו-2 הערות.');
    });

    it('detects the source from the file unless one is picked', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({ ...CLEAN, processed_employees_count: 0, source: 'yalam' });
        const { user } = await renderModal();
        const file = htmlFile();

        expect(screen.getByLabelText('מקור הנתונים')).toHaveDisplayValue('זיהוי אוטומטי מהקובץ');
        await user.upload(screen.getByLabelText('קובץ HTML'), file);
        await user.click(screen.getByRole('button', { name: 'ייבא עכשיו' }));

        // The result explains itself with the detected system
        expect(await screen.findByText(/שיוצא מ-Yalam/)).toBeInTheDocument();
        expect(importConstraintsFromHtml).toHaveBeenCalledWith(file, null, expect.any(String), 5);
    });

    it('lists the employees of the file it could not link', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({
            ...CLEAN,
            missing_employees: [{ external_id: '111', name: 'ישראל ישראלי' }, { external_id: '222', name: null }],
        });
        const { user, onClose } = await renderModal();

        await importFile(user);

        expect(await screen.findByText('האילוצים יובאו חלקית')).toBeInTheDocument();
        const warning = screen.getByText('2 עובדים מהקובץ לא יובאו').closest('[role="alert"]') as HTMLElement;
        // Named when the file names them, else by the ID alone
        expect(within(warning).getByText('ישראל ישראלי (111)')).toBeInTheDocument();
        expect(within(warning).getByText('222')).toBeInTheDocument();
        expect(warning).toHaveTextContent('מזהה ה-Mishmarot');
        expect(notify.success).not.toHaveBeenCalled();
        expect(onClose).not.toHaveBeenCalled();

        // The X and the footer button
        const [, footerClose] = screen.getAllByRole('button', { name: 'סגירה' });
        await user.click(footerClose);
        expect(onClose).toHaveBeenCalledOnce();
    });

    it('lists the employees who came in with no constraint at all', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({
            ...CLEAN,
            no_constraints_employees: [{ employee_id: 7, name: 'דנה כהן' }, { employee_id: 8, name: null }],
        });
        const { user, onClose } = await renderModal();

        await importFile(user);

        // Everyone was linked, so the import isn't partial, but the dialog stays open to name them
        expect(await screen.findByText('האילוצים יובאו')).toBeInTheDocument();
        const info = screen.getByText('2 עובדים ללא אילוצים בשבוע זה').closest('[role="status"]') as HTMLElement;
        expect(within(info).getByText('דנה כהן')).toBeInTheDocument();
        expect(within(info).getByText('עובד #8')).toBeInTheDocument();
        expect(info).toHaveTextContent('לא סומן להם אף אילוץ ב-Mishmarot');
        expect(screen.queryByText('לא נמצאו עובדים בקובץ')).not.toBeInTheDocument();
        expect(notify.success).not.toHaveBeenCalled();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('says when nobody in the file was found', async () => {
        vi.mocked(importConstraintsFromHtml).mockResolvedValue({ ...CLEAN, processed_employees_count: 0 });
        const { user } = await renderModal();

        await importFile(user);

        expect(await screen.findByText('לא נמצאו עובדים בקובץ')).toBeInTheDocument();
        expect(screen.getByText(/שיוצא מ-Mishmarot/)).toBeInTheDocument();
        expect(screen.queryByText('האילוצים יובאו חלקית')).not.toBeInTheDocument();
    });

    it('explains a refused import and stays open', async () => {
        vi.mocked(importConstraintsFromHtml).mockRejectedValue(apiError(400, 'import_no_shift_definitions'));
        const { user, onClose } = await renderModal();

        await importFile(user);

        expect(await screen.findByText('הייבוא נכשל')).toBeInTheDocument();
        expect(screen.getByText('לא הוגדרו משמרות לאתר זה. הגדר משמרות לפני ייבוא אילוצים.')).toBeInTheDocument();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('cancels', async () => {
        const { user, onClose } = await renderModal();

        await user.click(screen.getByRole('button', { name: 'ביטול' }));

        expect(onClose).toHaveBeenCalledOnce();
    });
});
