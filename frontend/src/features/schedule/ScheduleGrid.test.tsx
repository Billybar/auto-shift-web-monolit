import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { testPosition, testShift } from '@/test/fixtures';
import ScheduleGrid from './ScheduleGrid';
import type { ScheduleGridProps } from './ScheduleGrid';

const GUARD = testPosition(5);
const MORNING = testShift(1, { name: 'בוקר' });
const EVENING = testShift(2, { name: 'ערב', start_time: '15:00', end_time: '23:00', category: 'evening' });
const NIGHT = testShift(3, { name: 'לילה', start_time: '23:00', end_time: '07:00', category: 'night' });

const renderGrid = (props: Partial<ScheduleGridProps> = {}) => {
    const user = userEvent.setup();
    render(
        <ScheduleGrid
            weekDates={[new Date(2026, 10, 29)]}
            shiftDefinitions={[MORNING, EVENING, NIGHT]}
            positions={[GUARD]}
            demandMap={{}}
            assignments={[]}
            employeesMap={{}}
            {...props}
        />,
    );
    return { user };
};

/** Opens the edit menu of the shift named `name` and gives its items' names. */
const openMenu = async (user: ReturnType<typeof userEvent.setup>, name: string) => {
    const label = screen.getByText(name).closest('td')!;
    await user.click(within(label).getByRole('button', { name: 'עריכת משמרת' }));
    const menu = await screen.findByRole('menu');
    return within(menu).getAllByRole('menuitem').map(item => item.textContent?.trim());
};

describe('ScheduleGrid shift menu', () => {
    it('has no menu on a board that only shows', () => {
        renderGrid();

        expect(screen.queryByRole('button', { name: 'עריכת משמרת' })).not.toBeInTheDocument();
    });

    it("offers no move up on the first shift and no move down on the last", async () => {
        const { user } = renderGrid({ onMoveShift: vi.fn() });

        expect(await openMenu(user, 'בוקר')).toEqual(['הזז למטה']);
        await user.keyboard('{Escape}');
        expect(await openMenu(user, 'לילה')).toEqual(['הזז למעלה']);
    });

    it('moves the shift up or down', async () => {
        const onMoveShift = vi.fn();
        const { user } = renderGrid({ onMoveShift });

        await openMenu(user, 'ערב');
        await user.click(screen.getByRole('menuitem', { name: 'הזז למעלה' }));
        expect(onMoveShift).toHaveBeenLastCalledWith(EVENING.id, -1);

        await openMenu(user, 'ערב');
        await user.click(screen.getByRole('menuitem', { name: 'הזז למטה' }));
        expect(onMoveShift).toHaveBeenLastCalledWith(EVENING.id, 1);
    });

    it('waits while a move is saved', async () => {
        const onMoveShift = vi.fn();
        const { user } = renderGrid({ onMoveShift, movingShiftId: MORNING.id });

        await openMenu(user, 'ערב');

        expect(screen.getByRole('menuitem', { name: 'הזז למעלה' })).toHaveAttribute('aria-disabled', 'true');
    });

    it('shows the moves above the row items', async () => {
        const { user } = renderGrid({ onMoveShift: vi.fn(), onChangeSlots: vi.fn() });

        expect(await openMenu(user, 'ערב')).toEqual(['הזז למעלה', 'הזז למטה', 'הוסף שורה']);
    });

    it('adds a row, which can then be removed', async () => {
        const { user } = renderGrid({ onChangeSlots: vi.fn() });

        expect(await openMenu(user, 'בוקר')).toEqual(['הוסף שורה']);
        await user.click(screen.getByRole('menuitem', { name: 'הוסף שורה' }));

        expect(await openMenu(user, 'בוקר')).toEqual(['הוסף שורה', 'הסר שורה ריקה']);
    });
});
