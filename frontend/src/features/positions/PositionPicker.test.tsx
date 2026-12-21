import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { testPosition } from '@/test/fixtures';
import PositionPicker from './PositionPicker';

const SUPERVISOR = testPosition(1, { name: 'אחמ"ש' });
const CONTROLLER = testPosition(2, { name: 'בקר' });
const GUARD = testPosition(3, { name: 'מאבטח' });

const renderPicker = (selectedIds: number[], primaryId: number | null, otherIds: number[] = []) => {
    const onChange = vi.fn();
    render(
        <PositionPicker
            positions={[SUPERVISOR, CONTROLLER, GUARD]}
            selectedIds={selectedIds}
            primaryId={primaryId}
            otherIds={otherIds}
            onChange={onChange}
        />,
    );
    return { onChange, user: userEvent.setup() };
};

// The medal of a role's rank: 'ראשי', 'משני' or 'אחר'
const medal = (roleName: string, rankName: string) =>
    within(screen.getByRole('radiogroup', { name: `דרגת ${roleName}` })).getByRole('radio', { name: rankName });

describe('PositionPicker', () => {
    it("shows each selected role's rank as its checked medal", () => {
        renderPicker([1, 2, 3], 1, [3]);

        expect(medal('אחמ"ש', 'ראשי')).toHaveAttribute('aria-checked', 'true');
        expect(medal('בקר', 'משני')).toHaveAttribute('aria-checked', 'true');
        expect(medal('מאבטח', 'אחר')).toHaveAttribute('aria-checked', 'true');
        expect(medal('מאבטח', 'משני')).toHaveAttribute('aria-checked', 'false');
        // Roman numerals, so a rank never reads as a count
        expect(medal('מאבטח', 'ראשי')).toHaveTextContent(/^I$/);
        expect(medal('מאבטח', 'משני')).toHaveTextContent(/^II$/);
        expect(medal('מאבטח', 'אחר')).toHaveTextContent(/^III$/);
    });

    it('has no medals on a role that is not selected', () => {
        renderPicker([1], 1);

        expect(screen.queryByRole('radiogroup', { name: 'דרגת בקר' })).not.toBeInTheDocument();
    });

    it('ranks a secondary role other, and back', async () => {
        const { onChange, user } = renderPicker([1, 2, 3], 1, [3]);

        await user.click(medal('בקר', 'אחר'));
        expect(onChange).toHaveBeenLastCalledWith([1, 2, 3], 1, [3, 2]);

        await user.click(medal('מאבטח', 'משני'));
        expect(onChange).toHaveBeenLastCalledWith([1, 2, 3], 1, []);
    });

    it('makes a role primary, which takes it out of "other" and moves the old primary to secondary', async () => {
        const { onChange, user } = renderPicker([1, 2, 3], 1, [2, 3]);

        await user.click(medal('בקר', 'ראשי'));

        expect(onChange).toHaveBeenLastCalledWith([1, 2, 3], 2, [3]);
    });

    it('passes the primary on when it moves down a rank', async () => {
        const { onChange, user } = renderPicker([1, 2, 3], 1, [2]);

        await user.click(medal('אחמ"ש', 'אחר'));

        // The next role not ranked other takes over
        expect(onChange).toHaveBeenLastCalledWith([1, 2, 3], 3, [2, 1]);
    });

    it('keeps a single role primary', async () => {
        const { onChange, user } = renderPicker([2], 2);

        expect(medal('בקר', 'משני')).toBeDisabled();
        expect(medal('בקר', 'אחר')).toBeDisabled();
        await user.click(medal('בקר', 'ראשי'));
        expect(onChange).not.toHaveBeenCalled();
    });

    it('takes a role out of "other" when it is unticked', async () => {
        const { onChange, user } = renderPicker([1, 2, 3], 1, [3]);

        await user.click(screen.getByRole('button', { name: 'מאבטח' }));

        expect(onChange).toHaveBeenLastCalledWith([1, 2], 1, []);
    });

    it('passes the primary on to the next role not ranked other when it is unticked', async () => {
        const { onChange, user } = renderPicker([1, 2, 3], 1, [2]);

        await user.click(screen.getByRole('button', { name: 'אחמ"ש' }));

        expect(onChange).toHaveBeenLastCalledWith([2, 3], 3, [2]);
    });

    it('passes the primary to a role ranked other when no other role is left, and takes it out of "other"', async () => {
        const { onChange, user } = renderPicker([1, 2], 1, [2]);

        await user.click(screen.getByRole('button', { name: 'אחמ"ש' }));

        expect(onChange).toHaveBeenLastCalledWith([2], 2, []);
    });

    it('adds a role as secondary', async () => {
        const { onChange, user } = renderPicker([1], 1, []);

        await user.click(screen.getByRole('button', { name: 'מאבטח' }));
        expect(onChange).toHaveBeenLastCalledWith([1, 3], 1, []);
    });
});
