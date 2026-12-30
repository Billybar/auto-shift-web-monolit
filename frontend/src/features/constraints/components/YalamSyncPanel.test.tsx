import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { syncConstraintsFromSource } from '@/api/constraints';
import {
    deleteExternalAccount, getExternalAccounts, getYalamUnits, saveExternalAccount, sendYalamCode, verifyYalamCode,
} from '@/api/externalAccounts';
import { setLocationYalamUnit } from '@/api/locations';
import { upcomingSunday } from '@/lib/dates';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testLocation } from '@/test/fixtures';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { ExternalAccount, ImportConstraintsResult, LocationData, YalamUnitOption } from '@/types';
import ImportConstraintsModal from './ImportConstraintsModal';

vi.mock('@/api/externalAccounts');
vi.mock('@/api/constraints', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraints')>()),
    syncConstraintsFromSource: vi.fn(),
}));
vi.mock('@/api/locations', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/locations')>()),
    setLocationYalamUnit: vi.fn(),
}));

const ACCOUNT: ExternalAccount = { source: 'yalam', username: 'sched1', last_synced_at: null };
const unit = (compId: number, compName: string): YalamUnitOption => ({
    customer_id: 1021, branch_id: 1276, comp_id: compId, customer_name: 'לקוח', branch_name: 'סניף', comp_name: compName,
});
const UNIT_A = unit(18496, 'יחידה א');
const UNIT_B = unit(18497, 'יחידה ב');
const CLEAN: ImportConstraintsResult = {
    status: 'success', source: 'yalam', processed_employees_count: 4, imported_notes_count: 0, missing_employees: [], no_constraints_employees: [], department: null, unrecognized_cells: 0,
};

const renderModal = (location: LocationData = testLocation(5)) => {
    const onClose = vi.fn();
    const rendered = renderWithProviders(<ImportConstraintsModal locationId={5} onClose={onClose} />, {
        locations: [location],
    });
    return { ...rendered, onClose };
};

describe('YalamSyncPanel', () => {
    beforeEach(() => {
        vi.mocked(getExternalAccounts).mockResolvedValue([ACCOUNT]);
        vi.mocked(getYalamUnits).mockResolvedValue([UNIT_A]);
        vi.mocked(saveExternalAccount).mockResolvedValue({ account: ACCOUNT, code_sent_to: null });
        vi.mocked(sendYalamCode).mockResolvedValue({ account: null, code_sent_to: '***4567' });
        vi.mocked(verifyYalamCode).mockResolvedValue(ACCOUNT);
        vi.mocked(deleteExternalAccount).mockResolvedValue(undefined);
        vi.mocked(setLocationYalamUnit).mockResolvedValue(testLocation(5));
        vi.mocked(syncConstraintsFromSource).mockResolvedValue(CLEAN);
    });

    describe('without a saved login', () => {
        beforeEach(() => {
            vi.mocked(getExternalAccounts).mockResolvedValue([]);
        });

        it('connects the account, then offers the sync', async () => {
            const { user } = renderModal();

            await user.type(await screen.findByLabelText('שם משתמש ב-Yalam'), ' sched1 ');
            await user.type(screen.getByLabelText('סיסמה ב-Yalam'), 'secret');
            await user.click(screen.getByRole('button', { name: 'חבר חשבון' }));

            expect(await screen.findByText('sched1')).toBeInTheDocument();
            expect(saveExternalAccount).toHaveBeenCalledWith('yalam', { username: 'sched1', password: 'secret' });
            expect(notify.success).toHaveBeenCalledWith('חשבון Yalam חובר', expect.any(String));
            expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeInTheDocument();
        });

        it('asks for the code Yalam texted, and connects only after it', async () => {
            vi.mocked(saveExternalAccount).mockResolvedValue({ account: null, code_sent_to: '***4567' });
            const { user } = renderModal();

            await user.type(await screen.findByLabelText('שם משתמש ב-Yalam'), 'sched1');
            await user.type(screen.getByLabelText('סיסמה ב-Yalam'), 'secret');
            await user.click(screen.getByRole('button', { name: 'חבר חשבון' }));

            const code = await screen.findByLabelText('הקוד מה-SMS');
            expect(screen.getByText('***4567')).toBeInTheDocument();
            expect(notify.success).not.toHaveBeenCalled();
            await user.type(code, '482913');
            await user.click(screen.getByRole('button', { name: 'אימות' }));

            expect(await screen.findByRole('button', { name: 'סנכרן עכשיו' })).toBeInTheDocument();
            expect(verifyYalamCode).toHaveBeenCalledWith('482913');
            expect(notify.success).toHaveBeenCalledWith('חשבון Yalam חובר', expect.any(String));
            expect(sendYalamCode).not.toHaveBeenCalled();
        });

        it('sends the login again for a new code, and goes back to it on cancel', async () => {
            vi.mocked(saveExternalAccount).mockResolvedValue({ account: null, code_sent_to: '***4567' });
            vi.mocked(verifyYalamCode).mockRejectedValue(apiError(409, 'external_code_expired'));
            const { user } = renderModal();
            await user.type(await screen.findByLabelText('שם משתמש ב-Yalam'), 'sched1');
            await user.type(screen.getByLabelText('סיסמה ב-Yalam'), 'secret');
            await user.click(screen.getByRole('button', { name: 'חבר חשבון' }));
            await user.type(await screen.findByLabelText('הקוד מה-SMS'), '482913{Enter}');

            await user.click(await screen.findByRole('button', { name: 'שלח קוד חדש' }));

            // The login isn't saved yet, so the server can't text a code for a saved one
            await waitFor(() => expect(saveExternalAccount).toHaveBeenCalledTimes(2));
            expect(saveExternalAccount).toHaveBeenLastCalledWith('yalam', { username: 'sched1', password: 'secret' });
            expect(sendYalamCode).not.toHaveBeenCalled();

            await waitFor(() => expect(screen.getByRole('button', { name: 'ביטול' })).toBeEnabled());
            await user.click(screen.getByRole('button', { name: 'ביטול' }));
            expect(screen.getByLabelText('שם משתמש ב-Yalam')).toHaveValue('sched1');
        });

        it('needs a username and a password', async () => {
            const { user } = renderModal();

            await user.click(await screen.findByRole('button', { name: 'חבר חשבון' }));

            expect(screen.getByText('יש להזין שם משתמש וסיסמה של Yalam.')).toBeInTheDocument();
            expect(saveExternalAccount).not.toHaveBeenCalled();
        });

        it('explains a login Yalam refused, and keeps the form', async () => {
            vi.mocked(saveExternalAccount).mockRejectedValue(apiError(400, 'external_login_failed'));
            const { user } = renderModal();

            await user.type(await screen.findByLabelText('שם משתמש ב-Yalam'), 'sched1');
            await user.type(screen.getByLabelText('סיסמה ב-Yalam'), 'wrong');
            await user.click(screen.getByRole('button', { name: 'חבר חשבון' }));

            expect(await screen.findByText('החיבור נכשל')).toBeInTheDocument();
            expect(screen.getByText('Yalam לא קיבלה את שם המשתמש או הסיסמה. בדוק אותם ונסה שוב.')).toBeInTheDocument();
            expect(screen.getByLabelText('סיסמה ב-Yalam')).toBeInTheDocument();
        });
    });

    it('syncs the week with the only unit, remembers it on the location, and closes', async () => {
        const { user, onClose } = renderModal();

        await waitFor(() => expect(screen.getByLabelText('יחידה ב-Yalam')).toHaveDisplayValue('יחידה א'));
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
        expect(setLocationYalamUnit).toHaveBeenCalledWith(5, UNIT_A);
        expect(syncConstraintsFromSource).toHaveBeenCalledWith('yalam', upcomingSunday(), 5);
        expect(notify.success).toHaveBeenCalledWith('האילוצים סונכרנו מ-Yalam', 'עודכנו אילוצים עבור 4 עובדים.');
    });

    it("picks the location's saved unit, and doesn't save it again", async () => {
        vi.mocked(getYalamUnits).mockResolvedValue([UNIT_A, UNIT_B]);
        const saved = testLocation(5, { yalam_customer_id: 1021, yalam_branch_id: 1276, yalam_comp_id: 18497 });
        const { user, onClose } = renderModal(saved);

        await waitFor(() => expect(screen.getByLabelText('יחידה ב-Yalam')).toHaveDisplayValue('יחידה ב'));
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
        expect(setLocationYalamUnit).not.toHaveBeenCalled();
    });

    it('waits for a unit to be picked when the login sees several', async () => {
        vi.mocked(getYalamUnits).mockResolvedValue([UNIT_A, UNIT_B]);
        const { user } = renderModal();

        expect(await screen.findByRole('option', { name: 'יחידה ב' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeDisabled();

        await user.selectOptions(screen.getByLabelText('יחידה ב-Yalam'), 'יחידה ב');
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        await waitFor(() => expect(setLocationYalamUnit).toHaveBeenCalledWith(5, UNIT_B));
    });

    it('lists the Yalam employees it could not link', async () => {
        vi.mocked(syncConstraintsFromSource).mockResolvedValue({ ...CLEAN, missing_employees: [{ external_id: '90002', name: 'עובד 2' }] });
        const { user, onClose } = renderModal();

        await waitFor(() => expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeEnabled());
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        const warning = (await screen.findByText('1 עובדים מ-Yalam לא יובאו')).closest('[role="alert"]') as HTMLElement;
        expect(within(warning).getByText('עובד 2 (90002)')).toBeInTheDocument();
        expect(notify.success).not.toHaveBeenCalled();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('lists the Yalam employees who have no constraint this week', async () => {
        vi.mocked(syncConstraintsFromSource).mockResolvedValue({
            ...CLEAN, no_constraints_employees: [{ employee_id: 4, name: 'עובד 4' }],
        });
        const { user, onClose } = renderModal();

        await waitFor(() => expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeEnabled());
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        const info = (await screen.findByText('1 עובדים ללא אילוצים בשבוע זה')).closest('[role="status"]') as HTMLElement;
        expect(within(info).getByText('עובד 4')).toBeInTheDocument();
        expect(notify.success).not.toHaveBeenCalled();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('says when the unit has nobody', async () => {
        vi.mocked(syncConstraintsFromSource).mockResolvedValue({ ...CLEAN, processed_employees_count: 0 });
        const { user } = renderModal();

        await waitFor(() => expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeEnabled());
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        expect(await screen.findByText('לא נמצאו עובדים ב-Yalam')).toBeInTheDocument();
    });

    it('explains a failed sync and stays open', async () => {
        vi.mocked(syncConstraintsFromSource).mockRejectedValue(apiError(502, 'external_fetch_failed'));
        const { user, onClose } = renderModal();

        await waitFor(() => expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeEnabled());
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        expect(await screen.findByText('הסנכרון נכשל')).toBeInTheDocument();
        expect(screen.getByText('לא התקבלו נתונים מ-Yalam. נסה שוב בעוד מספר דקות.')).toBeInTheDocument();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('asks for a new code when Yalam ended the session, then lists the units', async () => {
        vi.mocked(getYalamUnits).mockRejectedValueOnce(apiError(409, 'external_code_required'));
        const { user } = renderModal();

        // Opening the dialog texts nobody
        const send = await screen.findByRole('button', { name: 'שלח קוד ב-SMS' });
        expect(sendYalamCode).not.toHaveBeenCalled();
        expect(screen.queryByText('טעינת היחידות מ-Yalam נכשלה')).not.toBeInTheDocument();

        await user.click(send);
        await user.type(await screen.findByLabelText('הקוד מה-SMS'), '482913{Enter}');

        await waitFor(() => expect(screen.getByLabelText('יחידה ב-Yalam')).toHaveDisplayValue('יחידה א'));
        expect(getYalamUnits).toHaveBeenCalledTimes(2);
    });

    it('asks for a new code when a sync needs one, and leaves the sync to the user', async () => {
        vi.mocked(syncConstraintsFromSource).mockRejectedValueOnce(apiError(409, 'external_code_required'));
        const { user, onClose } = renderModal();
        await waitFor(() => expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeEnabled());
        await user.click(screen.getByRole('button', { name: 'סנכרן עכשיו' }));

        await user.click(await screen.findByRole('button', { name: 'שלח קוד ב-SMS' }));
        await user.type(await screen.findByLabelText('הקוד מה-SMS'), '482913{Enter}');

        const sync = await screen.findByRole('button', { name: 'סנכרן עכשיו' });
        expect(syncConstraintsFromSource).toHaveBeenCalledTimes(1);
        expect(screen.queryByText('הסנכרון נכשל')).not.toBeInTheDocument();
        // The units were listed already
        expect(getYalamUnits).toHaveBeenCalledTimes(1);

        await user.click(sync);
        await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
    });

    it('can disconnect or replace the login instead of asking for a code', async () => {
        vi.mocked(getYalamUnits).mockRejectedValue(apiError(409, 'external_code_required'));
        const { user } = renderModal();
        await screen.findByRole('button', { name: 'שלח קוד ב-SMS' });

        await user.click(screen.getByRole('button', { name: 'החלף חשבון' }));

        expect(screen.getByLabelText('שם משתמש ב-Yalam')).toHaveValue('sched1');
        expect(screen.queryByRole('button', { name: 'שלח קוד ב-SMS' })).not.toBeInTheDocument();
    });

    it('offers to replace a login whose password changed in Yalam', async () => {
        vi.mocked(getYalamUnits).mockRejectedValue(apiError(400, 'external_login_failed'));
        const { user } = renderModal();

        expect(await screen.findByText('טעינת היחידות מ-Yalam נכשלה')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'החלף חשבון' }));

        expect(screen.getByLabelText('שם משתמש ב-Yalam')).toHaveValue('sched1');
        await user.click(screen.getByRole('button', { name: 'ביטול' }));
        expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeInTheDocument();
    });

    it('disconnects after the user confirms', async () => {
        const { user } = renderModal();

        await user.click(await screen.findByRole('button', { name: 'נתק' }));
        await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'נתק' }));

        expect(await screen.findByLabelText('שם משתמש ב-Yalam')).toBeInTheDocument();
        expect(deleteExternalAccount).toHaveBeenCalledWith('yalam');
    });

    it('shows a failed disconnect in the panel, and keeps the login', async () => {
        vi.mocked(deleteExternalAccount).mockRejectedValue(apiError(500));
        const { user } = renderModal();

        await user.click(await screen.findByRole('button', { name: 'נתק' }));
        await user.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'נתק' }));

        expect(await screen.findByText('ניתוק החשבון נכשל')).toBeInTheDocument();
        expect(screen.getByText('sched1')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'סנכרן עכשיו' })).toBeInTheDocument();
        expect(notify.error).not.toHaveBeenCalled();
    });

    it('reuses the units it listed when the modal is opened again', async () => {
        const { client, unmount } = renderModal();
        expect(await screen.findByRole('option', { name: 'יחידה א' })).toBeInTheDocument();
        unmount();

        renderWithProviders(<ImportConstraintsModal locationId={5} onClose={vi.fn()} />, {
            locations: [testLocation(5)], client,
        });

        expect(await screen.findByRole('option', { name: 'יחידה א' })).toBeInTheDocument();
        expect(getYalamUnits).toHaveBeenCalledTimes(1);
    });

    it('shows an error with a retry when the saved login fails to load', async () => {
        vi.mocked(getExternalAccounts).mockRejectedValue(apiError(500));
        renderModal();

        expect(await screen.findByText('טעינת פרטי החיבור ל-Yalam נכשלה', {}, { timeout: 3000 })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'נסה שוב' })).toBeInTheDocument();
    });
});
