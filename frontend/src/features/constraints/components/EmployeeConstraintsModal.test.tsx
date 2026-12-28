import { screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
    getDefaultConstraints, getEmployeeConstraints, saveDefaultConstraints, syncEmployeeConstraints,
} from '@/api/constraints';
import { getConstraintGroups } from '@/api/constraintGroups';
import { getShiftDefinitions } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testConstraintGroup, testEmployee, testShift } from '@/test/fixtures';
import { renderWithProviders } from '@/test/renderWithProviders';
import EmployeeConstraintsModal from './EmployeeConstraintsModal';

vi.mock('@/api/constraints', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraints')>()),
    getEmployeeConstraints: vi.fn(),
    syncEmployeeConstraints: vi.fn(),
    getDefaultConstraints: vi.fn(),
    saveDefaultConstraints: vi.fn(),
}));

vi.mock('@/api/shiftDefinitions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/shiftDefinitions')>()),
    getShiftDefinitions: vi.fn(),
}));

vi.mock('@/api/constraintGroups', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraintGroups')>()),
    getConstraintGroups: vi.fn(),
}));

const renderModal = () => {
    const callbacks = { onClose: vi.fn(), onSaved: vi.fn() };
    const rendered = renderWithProviders(
        <EmployeeConstraintsModal employee={testEmployee(7)} isManager weekStart="2026-10-25" {...callbacks} />,
    );
    return { ...rendered, ...callbacks };
};

/** The save button called `name`, once the board is loaded and can be saved. */
const readySaveButton = async (name: string) => {
    const button = await screen.findByRole('button', { name });
    await waitFor(() => expect(button).toBeEnabled());
    return button;
};

describe('EmployeeConstraintsModal', () => {
    beforeEach(() => {
        vi.mocked(getEmployeeConstraints).mockResolvedValue({ constraints: [], note: null, uses_defaults: false, long_shifts: [] });
        vi.mocked(syncEmployeeConstraints).mockResolvedValue({ detail: 'ok', saved_constraints_count: 0 });
        vi.mocked(getDefaultConstraints).mockResolvedValue({ employee_id: 7, constraints: [], long_shifts: [] });
        vi.mocked(saveDefaultConstraints).mockResolvedValue({ employee_id: 7, constraints: [], long_shifts: [] });
        vi.mocked(getShiftDefinitions).mockResolvedValue([testShift(1)]);
        vi.mocked(getConstraintGroups).mockResolvedValue([testConstraintGroup(1)]);
    });

    it('closes after the week is saved', async () => {
        const { user, onClose, onSaved } = renderModal();

        await user.click(await readySaveButton('שמור אילוצים'));

        await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
        expect(onSaved).toHaveBeenCalledOnce();
    });

    it('closes after the default constraints are saved', async () => {
        const { user, onClose, onSaved } = renderModal();

        await user.click(await screen.findByRole('tab', { name: 'אילוצים קבועים' }));
        await user.click(await readySaveButton('שמור אילוצים קבועים'));

        await waitFor(() => expect(onClose).toHaveBeenCalledOnce());
        expect(onSaved).toHaveBeenCalledOnce();
        expect(saveDefaultConstraints).toHaveBeenCalledOnce();
    });

    it('stays open when saving the default constraints fails', async () => {
        vi.mocked(saveDefaultConstraints).mockRejectedValue(apiError(500));
        const { user, onClose, onSaved } = renderModal();

        await user.click(await screen.findByRole('tab', { name: 'אילוצים קבועים' }));
        await user.click(await readySaveButton('שמור אילוצים קבועים'));

        await waitFor(() => expect(notify.error).toHaveBeenCalledOnce());
        expect(onClose).not.toHaveBeenCalled();
        expect(onSaved).not.toHaveBeenCalled();
    });
});
