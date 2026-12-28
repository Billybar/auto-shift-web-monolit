import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ComponentProps } from 'react';
import { describe, expect, it, vi } from 'vitest';

import ScheduleToolbar from './ScheduleToolbar';

type Actions = NonNullable<ComponentProps<typeof ScheduleToolbar>['actions']>;

const renderToolbar = (overrides: Partial<Actions> = {}) => {
    const actions: Actions = {
        isPublished: false, canTuneWeights: true, isGenerating: false, isChecking: false, isSaving: false, isUpdatingPublication: false,
        useLongShifts: false, onUseLongShiftsChange: vi.fn(),
        onTuneWeights: vi.fn(), onOpenRules: vi.fn(), onAutoAssign: vi.fn(), onCheck: vi.fn(), onSave: vi.fn(), onPublish: vi.fn(), onUnpublish: vi.fn(),
        onOpenCopies: vi.fn(), copiesUsage: '1/2',
        ...overrides,
    };
    render(<ScheduleToolbar weekStart={new Date(2026, 11, 13)} onPrevWeek={vi.fn()} onNextWeek={vi.fn()} actions={actions} />);
    return actions;
};

describe('ScheduleToolbar saved copies', () => {
    it('opens them, showing how many places are used', async () => {
        const { onOpenCopies } = renderToolbar();
        await userEvent.click(screen.getByRole('button', { name: 'עותקים (1/2)' }));
        expect(onOpenCopies).toHaveBeenCalled();
    });

    it('is offered without the count until the list loads', () => {
        renderToolbar({ copiesUsage: null });
        expect(screen.getByRole('button', { name: 'עותקים' })).toBeEnabled();
    });

    it('waits for a running auto-assign or save', () => {
        renderToolbar({ isGenerating: true });
        expect(screen.getByRole('button', { name: 'עותקים (1/2)' })).toBeDisabled();
    });
});

describe('ScheduleToolbar scheduling rules', () => {
    it('opens the location rules', async () => {
        const { onOpenRules } = renderToolbar();
        await userEvent.click(screen.getByRole('button', { name: 'כללי שיבוץ' }));
        expect(onOpenRules).toHaveBeenCalled();
    });
});

describe('ScheduleToolbar long shifts', () => {
    const option = () => screen.getByRole('checkbox', { name: 'השלמה במשמרות ארוכות' });

    it('is a choice for auto-assign, off until ticked', async () => {
        const { onUseLongShiftsChange } = renderToolbar();
        expect(option()).not.toBeChecked();
        await userEvent.click(option());
        expect(onUseLongShiftsChange).toHaveBeenCalledWith(true);
    });

    it("can't change during a run", () => {
        renderToolbar({ useLongShifts: true, isGenerating: true });
        expect(option()).toBeChecked();
        expect(option()).toBeDisabled();
    });
});

describe('ScheduleToolbar export', () => {
    const exports = { onExportToYalam: vi.fn(), yalamDisabledReason: null, onExportToMishmarot: vi.fn() };

    it('opens the systems under one button', async () => {
        renderToolbar({ exports });
        expect(screen.queryByRole('menuitem')).not.toBeInTheDocument();

        await userEvent.click(screen.getByRole('button', { name: 'ייצוא' }));
        expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual(['ל-Yalam', 'ל-Mishmarot']);

        await userEvent.click(screen.getByRole('menuitem', { name: 'ל-Mishmarot' }));
        expect(exports.onExportToMishmarot).toHaveBeenCalledTimes(1);
        expect(exports.onExportToYalam).not.toHaveBeenCalled();
    });

    it('waits for a running auto-assign or save', () => {
        renderToolbar({ exports, isSaving: true });
        expect(screen.getByRole('button', { name: 'ייצוא' })).toBeDisabled();
    });
});
