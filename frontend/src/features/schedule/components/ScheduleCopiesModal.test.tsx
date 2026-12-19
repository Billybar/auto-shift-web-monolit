import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createScheduleCopy, deleteScheduleCopy, getScheduleCopies, loadScheduleCopy } from '@/api/scheduleCopies';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { Assignment, ScheduleCopy } from '@/types';
import ScheduleCopiesModal from './ScheduleCopiesModal';
import type { ScheduleCopiesModalProps } from './ScheduleCopiesModal';

vi.mock('@/api/scheduleCopies');

const LOCATION = 5;
const WEEK = '2026-12-13';
const BOARD: Assignment[] = [{ employee_id: 7, shift_id: 1, position_id: 3, date: WEEK }];

const copy = (id: number, name: string, overrides: Partial<ScheduleCopy> = {}): ScheduleCopy => ({
    id, slot: id, name, created_at: '2026-12-10T10:00:00Z', created_by_name: 'דנה לוי', ...overrides,
});
const FIRST = copy(1, 'ראשון');
const SECOND = copy(2, 'שני', { created_by_name: null });

const renderModal = (props: Partial<ScheduleCopiesModalProps> = {}) => {
    const handlers = { onLoad: vi.fn(), onBackToSaved: vi.fn(), onClose: vi.fn() };
    return {
        ...handlers,
        ...renderWithProviders(
            <ScheduleCopiesModal locationId={LOCATION} weekStart={WEEK} assignments={BOARD} isDirty={false} {...handlers} {...props} />,
        ),
    };
};

const saveButton = () => screen.getByRole('button', { name: 'שמירת עותק של הלוח' });
const confirmWith = async (user: ReturnType<typeof renderModal>['user'], button: string) => {
    await user.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: button }));
};

describe('ScheduleCopiesModal', () => {
    beforeEach(() => {
        vi.mocked(getScheduleCopies).mockResolvedValue([FIRST]);
        vi.mocked(createScheduleCopy).mockResolvedValue(SECOND);
        vi.mocked(deleteScheduleCopy).mockResolvedValue(undefined);
        vi.mocked(loadScheduleCopy).mockResolvedValue({ assignments: BOARD, skipped: [] });
    });

    describe('the list', () => {
        it('shows each copy with who saved it', async () => {
            vi.mocked(getScheduleCopies).mockResolvedValue([FIRST, SECOND]);
            renderModal();

            const rows = await screen.findAllByRole('listitem');
            expect(rows).toHaveLength(2);
            expect(rows[0]).toHaveTextContent('ראשון');
            expect(rows[0]).toHaveTextContent('דנה לוי');
            expect(rows[1]).not.toHaveTextContent('null');
        });

        it('says when there are none', async () => {
            vi.mocked(getScheduleCopies).mockResolvedValue([]);
            renderModal();
            expect(await screen.findByText('עדיין אין עותקים לשבוע הזה.')).toBeInTheDocument();
        });

        it('shows a failed load in place of the form, and retries', async () => {
            vi.mocked(getScheduleCopies).mockRejectedValueOnce(apiError(403));
            const { user } = renderModal();

            expect(await screen.findByText('טעינת העותקים נכשלה')).toBeInTheDocument();
            expect(screen.queryByLabelText('שם העותק')).not.toBeInTheDocument();
            await user.click(screen.getByRole('button', { name: 'נסה שוב' }));
            expect(await screen.findByText('ראשון')).toBeInTheDocument();
        });
    });

    describe('saving', () => {
        it('saves the board under the trimmed name and closes', async () => {
            const { user, onClose } = renderModal();
            const name = await screen.findByLabelText('שם העותק');
            expect(saveButton()).toBeDisabled();

            await user.type(name, '  לפני  ');
            await user.click(saveButton());

            await waitFor(() => expect(onClose).toHaveBeenCalled());
            expect(createScheduleCopy).toHaveBeenCalledWith(LOCATION, WEEK, { name: 'לפני', assignments: BOARD, replaceId: null });
            expect(notify.success).toHaveBeenCalledWith('העותק נשמר', expect.stringContaining('לפני'));
        });

        it('has nothing to save from an empty board', async () => {
            renderModal({ assignments: [] });
            expect(await screen.findByLabelText('שם העותק')).toBeDisabled();
            expect(screen.getByText('הלוח ריק, אין מה לשמור.')).toBeInTheDocument();
            expect(saveButton()).toBeDisabled();
        });

        it('asks which copy to replace once every place is used', async () => {
            vi.mocked(getScheduleCopies).mockResolvedValue([FIRST, SECOND]);
            const { user, onClose } = renderModal();
            await user.type(await screen.findByLabelText('שם העותק'), 'חדש');
            expect(saveButton()).toBeDisabled();

            await user.selectOptions(screen.getByLabelText('העותק שיוחלף'), '2');
            await user.click(saveButton());
            expect(await screen.findByRole('alertdialog')).toHaveAccessibleName('להחליף את העותק "שני"?');
            await confirmWith(user, 'ביטול');
            expect(createScheduleCopy).not.toHaveBeenCalled();

            await user.click(saveButton());
            await confirmWith(user, 'החלפה');
            await waitFor(() => expect(onClose).toHaveBeenCalled());
            expect(createScheduleCopy).toHaveBeenCalledWith(LOCATION, WEEK, { name: 'חדש', assignments: BOARD, replaceId: 2 });
        });

        it('stays open on a failure, and offers the replacement when a colleague took the last place', async () => {
            vi.mocked(createScheduleCopy).mockRejectedValue(apiError(409, 'schedule_copies_full', { limit: 2 }));
            const { user, onClose } = renderModal();
            await user.type(await screen.findByLabelText('שם העותק'), 'חדש');
            vi.mocked(getScheduleCopies).mockResolvedValue([FIRST, SECOND]);

            await user.click(saveButton());

            expect(await screen.findByText('שמירת העותק נכשלה')).toBeInTheDocument();
            expect(screen.getByRole('alert')).toHaveTextContent('כבר שמורים 2 עותקים');
            expect(await screen.findByLabelText('העותק שיוחלף')).toBeInTheDocument();
            expect(screen.getByLabelText('שם העותק')).toHaveValue('חדש');
            expect(onClose).not.toHaveBeenCalled();
        });
    });

    describe('loading', () => {
        const loadButton = () => screen.findByRole('button', { name: 'טעינה ללוח: ראשון' });

        it('hands the cards over without asking when the board has no edits', async () => {
            const { user, onLoad } = renderModal();
            await user.click(await loadButton());

            await waitFor(() => expect(onLoad).toHaveBeenCalledWith(FIRST, { assignments: BOARD, skipped: [] }));
            expect(vi.mocked(loadScheduleCopy).mock.calls[0][0]).toBe(1);
        });

        it('asks before dropping unsaved edits', async () => {
            const { user, onLoad } = renderModal({ isDirty: true });

            await user.click(await loadButton());
            await confirmWith(user, 'ביטול');
            expect(loadScheduleCopy).not.toHaveBeenCalled();

            await user.click(await loadButton());
            await confirmWith(user, 'טעינה ללוח');
            await waitFor(() => expect(onLoad).toHaveBeenCalled());
        });

        it('says when the copy is gone, and refreshes the list', async () => {
            vi.mocked(loadScheduleCopy).mockRejectedValue(apiError(404));
            const { user, onLoad } = renderModal();
            const button = await loadButton();
            vi.mocked(getScheduleCopies).mockResolvedValue([]);

            await user.click(button);

            expect(await screen.findByText('טעינת העותק נכשלה')).toBeInTheDocument();
            expect(screen.getByRole('alert')).toHaveTextContent('העותק כבר לא קיים');
            expect(await screen.findByText('עדיין אין עותקים לשבוע הזה.')).toBeInTheDocument();
            expect(onLoad).not.toHaveBeenCalled();
        });
    });

    describe('deleting', () => {
        const deleteButton = () => screen.findByRole('button', { name: 'מחיקת העותק ראשון' });

        it('deletes once confirmed and updates the list', async () => {
            const { user } = renderModal();
            await user.click(await deleteButton());
            await confirmWith(user, 'ביטול');
            expect(deleteScheduleCopy).not.toHaveBeenCalled();

            vi.mocked(getScheduleCopies).mockResolvedValue([]);
            await user.click(await deleteButton());
            await confirmWith(user, 'מחיקה');

            expect(await screen.findByText('עדיין אין עותקים לשבוע הזה.')).toBeInTheDocument();
            expect(vi.mocked(deleteScheduleCopy).mock.calls[0][0]).toBe(1);
        });

        it('shows a failure in the dialog', async () => {
            vi.mocked(deleteScheduleCopy).mockRejectedValue(apiError(500));
            const { user } = renderModal();
            await user.click(await deleteButton());
            await confirmWith(user, 'מחיקה');
            expect(await screen.findByText('מחיקת העותק נכשלה')).toBeInTheDocument();
        });
    });

    describe('back to the saved schedule', () => {
        it('is offered only with unsaved edits', async () => {
            renderModal();
            await screen.findByText('ראשון');
            expect(screen.queryByRole('button', { name: 'חזרה לסידור השמור' })).not.toBeInTheDocument();
        });

        it('asks first', async () => {
            const { user, onBackToSaved } = renderModal({ isDirty: true });

            await user.click(await screen.findByRole('button', { name: 'חזרה לסידור השמור' }));
            await confirmWith(user, 'ביטול');
            expect(onBackToSaved).not.toHaveBeenCalled();

            await user.click(screen.getByRole('button', { name: 'חזרה לסידור השמור' }));
            await confirmWith(user, 'חזרה לסידור');
            await waitFor(() => expect(onBackToSaved).toHaveBeenCalled());
        });
    });

    it('closes from its button', async () => {
        const { user, onClose } = renderModal();
        await screen.findByText('ראשון');
        await user.click(screen.getByRole('button', { name: 'סגירה' }));
        expect(onClose).toHaveBeenCalled();
    });
});
