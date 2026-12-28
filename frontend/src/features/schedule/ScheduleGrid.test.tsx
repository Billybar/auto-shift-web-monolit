import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { testPosition, testShift } from '@/test/fixtures';
import { formatDayLabel } from './hooks/scheduleLabels';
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

/** Opens the sub menu `sub` of the open shift menu and gives its choices. */
const openSubMenu = async (user: ReturnType<typeof userEvent.setup>, sub: string) => {
    await user.click(screen.getByRole('menuitem', { name: sub }));
    return within(await screen.findByRole('menu', { name: sub })).getAllByRole('menuitemradio');
};

// A choice is clicked without moving the pointer there: in jsdom, with no layout, the pointer leaving the
// sub menu's trigger closes the sub menu (a browser keeps it open while the pointer heads into it)
const pick = (choice: HTMLElement) => fireEvent.click(choice);

const labelCell = (name: string) => screen.getByText(name).closest('td')!;

describe('ScheduleGrid shift look', () => {
    it('offers the line and the colour between the moves and the row items', async () => {
        const { user } = renderGrid({ onMoveShift: vi.fn(), onUpdateShiftAppearance: vi.fn(), onChangeSlots: vi.fn() });

        expect(await openMenu(user, 'ערב')).toEqual(['הזז למעלה', 'הזז למטה', 'קו מתחת למשמרת', 'צבע רקע', 'הוסף שורה']);
    });

    it('offers no line under the last shift', async () => {
        const { user } = renderGrid({ onUpdateShiftAppearance: vi.fn() });

        expect(await openMenu(user, 'לילה')).toEqual(['צבע רקע']);
    });

    it('sets the line under the shift', async () => {
        const onUpdateShiftAppearance = vi.fn();
        const { user } = renderGrid({ onUpdateShiftAppearance });
        await openMenu(user, 'בוקר');

        const choices = await openSubMenu(user, 'קו מתחת למשמרת');
        expect(choices.map(c => c.textContent)).toEqual(['אוטומטי', 'ללא קו', 'קו בינוני', 'קו עבה']);
        expect(choices[0]).toHaveAttribute('aria-checked', 'true');
        pick(choices[3]);

        expect(onUpdateShiftAppearance).toHaveBeenCalledWith(MORNING.id, { divider_below: 'thick' });
    });

    it('sets the colour, and clears it', async () => {
        const onUpdateShiftAppearance = vi.fn();
        const { user } = renderGrid({
            onUpdateShiftAppearance,
            shiftDefinitions: [MORNING, { ...EVENING, color: 'EFF6FF' }, NIGHT],
        });

        await openMenu(user, 'בוקר');
        pick((await openSubMenu(user, 'צבע רקע'))[2]);
        expect(onUpdateShiftAppearance).toHaveBeenLastCalledWith(MORNING.id, { color: 'ECFDF5' });

        await openMenu(user, 'ערב');
        const choices = await openSubMenu(user, 'צבע רקע');
        expect(choices[1]).toHaveAccessibleName('כחול');
        expect(choices[1]).toHaveAttribute('aria-checked', 'true');
        pick(choices[0]);
        expect(onUpdateShiftAppearance).toHaveBeenLastCalledWith(EVENING.id, { color: null });
    });

    it('waits while a look change is saved', async () => {
        const { user } = renderGrid({ onUpdateShiftAppearance: vi.fn(), savingAppearanceId: NIGHT.id });

        await openMenu(user, 'בוקר');

        expect(screen.getByRole('menuitem', { name: 'צבע רקע' })).toHaveAttribute('aria-disabled', 'true');
    });

    it("paints the shift's label and day cells with its colour", () => {
        renderGrid({ shiftDefinitions: [MORNING, { ...EVENING, color: 'ECFDF5' }, NIGHT] });

        const row = labelCell('ערב').closest('tr')!;
        // The label and the one day of the week
        expect(row.querySelectorAll('td')).toHaveLength(2);
        row.querySelectorAll('td').forEach(cell => expect(cell).toHaveStyle({ backgroundColor: '#ecfdf5' }));
        expect(labelCell('בוקר')).not.toHaveAttribute('style');
    });

    it('draws the line each shift chose above the next one', () => {
        renderGrid({ shiftDefinitions: [{ ...MORNING, divider_below: 'none' }, { ...EVENING, divider_below: 'medium' }, NIGHT] });

        expect(labelCell('בוקר')).not.toHaveClass('border-t-2');
        expect(labelCell('ערב')).toHaveClass('border-t-2');
        expect(labelCell('ערב')).not.toHaveClass('border-t-[6px]');
        expect(labelCell('לילה')).toHaveClass('border-t-[3px]');
    });
});

describe('ScheduleGrid freeze', () => {
    const SUN = '2026-11-29';
    const SUN_LABEL = formatDayLabel(SUN);

    /** The grid's freeze, with nothing frozen unless the test says so. */
    const makeFreeze = (overrides: Partial<NonNullable<ScheduleGridProps['freeze']>> = {}) => ({
        isRowFrozen: () => false, isDateFrozen: () => false, isFrozenByPart: () => false, isFrozen: () => false,
        toggleRow: vi.fn(), toggleDate: vi.fn(), toggleCard: vi.fn(),
        ...overrides,
    });

    it('has no locks on a board that only shows', () => {
        renderGrid();

        expect(screen.queryByRole('button', { name: /הקפאה/ })).not.toBeInTheDocument();
    });

    it('freezes a row or a day from its lock', async () => {
        const freeze = makeFreeze();
        const { user } = renderGrid({ freeze });

        await user.click(screen.getByRole('button', { name: `הקפאה: ערב · ${GUARD.name}` }));
        expect(freeze.toggleRow).toHaveBeenCalledWith(EVENING.id, GUARD.id);

        await user.click(screen.getByRole('button', { name: `הקפאה: ${SUN_LABEL}` }));
        expect(freeze.toggleDate).toHaveBeenCalledWith(SUN);
    });

    it('shows which locks are closed', () => {
        renderGrid({ freeze: makeFreeze({ isRowFrozen: shiftId => shiftId === MORNING.id, isDateFrozen: () => true }) });

        expect(screen.getByRole('button', { name: `ביטול הקפאה: בוקר · ${GUARD.name}` })).toHaveAttribute('aria-pressed', 'true');
        expect(screen.getByRole('button', { name: `הקפאה: ערב · ${GUARD.name}` })).toHaveAttribute('aria-pressed', 'false');
        expect(screen.getByRole('button', { name: `ביטול הקפאה: ${SUN_LABEL}` })).toHaveAttribute('aria-pressed', 'true');
    });

    it('marks the cards of a frozen employee only', () => {
        const card = (employeeId: number) => ({ employee_id: employeeId, shift_id: MORNING.id, position_id: GUARD.id, date: SUN });
        renderGrid({
            assignments: [card(8), card(9)],
            freeze: makeFreeze({ isFrozen: cell => cell.employeeId === 9 }),
        });

        const tooltip = (name: string) => screen.getByText(name).closest('[draggable]')!.getAttribute('title');
        expect(tooltip('Emp #8')).not.toContain('מוקפא');
        expect(tooltip('Emp #9')).toContain('מוקפא');
    });

    it('freezes a chip from its lock, unless a wider part already froze it', async () => {
        const card = (employeeId: number) => ({ employee_id: employeeId, shift_id: MORNING.id, position_id: GUARD.id, date: SUN });
        const freeze = makeFreeze({ isFrozen: cell => cell.employeeId === 9, isFrozenByPart: cell => cell.employeeId === 9 });
        const { user } = renderGrid({ assignments: [card(8), card(9)], freeze });

        await user.click(screen.getByRole('button', { name: `הקפאה: Emp #8 · בוקר · ${SUN_LABEL}` }));

        expect(freeze.toggleCard).toHaveBeenCalledWith({ employeeId: 8, shiftId: MORNING.id, date: SUN });
        expect(screen.queryByRole('button', { name: /Emp #9/ })).not.toBeInTheDocument();
    });
});

describe('ScheduleGrid long shifts', () => {
    const DATE = '2026-11-29';
    const demandMap = Object.fromEntries([MORNING, EVENING, NIGHT].map(({ id }) => [
        `${id}|${DATE}|${GUARD.id}`,
        { shift_id: id, position_id: GUARD.id, date: DATE, required_employees: id === EVENING.id ? 2 : 1, is_override: false },
    ]));
    const card = (employee_id: number, shift_id: number, start_time?: string, end_time?: string) =>
        ({ employee_id, shift_id, position_id: GUARD.id, date: DATE, start_time, end_time });

    it('marks only the slot the pair covers', () => {
        renderGrid({
            demandMap, onChangeSlots: vi.fn(),
            assignments: [card(1, MORNING.id, '07:00', '19:00'), card(2, NIGHT.id, '19:00', '07:00')],
        });

        expect(screen.getAllByText('מכוסה')).toHaveLength(1);
        expect(screen.getAllByRole('button', { name: 'הסר עמדה' })).toHaveLength(1);
    });

    it('leaves the slots empty when one of the two is back to its regular hours', () => {
        renderGrid({
            demandMap, onChangeSlots: vi.fn(),
            assignments: [card(1, MORNING.id, '07:00', '15:00'), card(2, NIGHT.id, '19:00', '07:00')],
        });

        expect(screen.queryByText('מכוסה')).not.toBeInTheDocument();
        expect(screen.getAllByRole('button', { name: 'הסר עמדה' })).toHaveLength(2);
    });
});
