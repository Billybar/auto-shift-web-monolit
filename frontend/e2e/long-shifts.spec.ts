import type { APIRequestContext, Page } from '@playwright/test';
import { confirmDialog, expect, test, toast } from './fixtures';

const DAY_MS = 24 * 60 * 60 * 1000;

/**
 * Leaves two guards for the whole of Sunday, both willing to work long: everyone else can't work that day.
 * It replaces the week's seeded marks, so the other days are easy to fill.
 */
async function leaveTwoOnSunday(page: Page, request: APIRequestContext, sunday: string) {
    const token = await page.evaluate(() => localStorage.getItem('access_token'));
    const headers = { Authorization: `Bearer ${token}` };
    const read = async (path: string) => {
        const response = await request.get(path, { headers });
        expect(response.ok(), path).toBe(true);
        return response.json();
    };
    const employees: { id: number; location_id: number; position_ids: number[] }[] = await read('/api/employees/');
    const groups: { id: number; shift_ids: number[] }[] =
        await read(`/api/constraint-groups/?location_id=${employees[0].location_id}`);
    const shifts: { id: number; category: string }[] =
        await read(`/api/shift-definitions/?location_id=${employees[0].location_id}`);
    const rowOf = (category: string) =>
        groups.find(group => group.shift_ids.some(id => shifts.find(shift => shift.id === id)?.category === category))!.id;

    // The guard role is the one most of the team holds
    const holders = (positionId: number) => employees.filter(e => e.position_ids.includes(positionId)).length;
    const [guard] = [...new Set(employees.flatMap(e => e.position_ids))].sort((a, b) => holders(b) - holders(a));
    const staying = employees.filter(e => e.position_ids.length === 1 && e.position_ids[0] === guard).slice(0, 2);
    expect(staying).toHaveLength(2);

    const saturday = new Date(Date.parse(sunday) + 6 * DAY_MS).toISOString().slice(0, 10);
    for (const employee of employees) {
        const stays = staying.includes(employee);
        const response = await request.post('/api/constraints/sync', {
            headers,
            params: { employee_id: employee.id, start_date: sunday, end_date: saturday },
            data: {
                constraints: stays ? [] : groups.map(group => (
                    { employee_id: employee.id, group_id: group.id, date: sunday, constraint_type: 'cannot_work' }
                )),
                long_shifts: stays ? ['morning', 'night'].map(category => ({ group_id: rowOf(category), date: sunday })) : [],
            },
        });
        expect(response.ok(), await response.text()).toBe(true);
    }
}

async function autoAssign(page: Page) {
    const solved = page.waitForResponse(r => r.url().includes('/api/assignments/auto-generate/'), { timeout: 30_000 });
    await page.getByRole('button', { name: 'שיבוץ אוטומטי' }).click();
    const response = await solved;
    return { url: new URL(response.url()), body: await response.json() };
}

test('two long shifts cover an empty evening, only when the scheduler asks for it', async ({ managerPage: page, request }) => {
    const covered = page.getByText('מכוסה', { exact: true });
    const emptySlots = page.getByRole('button', { name: 'הסר עמדה' });
    const longOption = page.getByRole('checkbox', { name: 'השלמה במשמרות ארוכות' });
    const { url: { searchParams } } = await autoAssign(page);
    await leaveTwoOnSunday(page, request, searchParams.get('start_date')!);

    // Off by default: Sunday's slots stay empty
    await expect(longOption).not.toBeChecked();
    const off = await autoAssign(page);
    expect(off.url.searchParams.has('use_long_shifts')).toBe(false);
    expect(off.body.long_covers).toEqual([]);
    await expect(covered).toHaveCount(0);
    const emptyBefore = await emptySlots.count();
    expect(emptyBefore).toBeGreaterThan(0);

    // On: the two work 12 hours each, and one evening slot needs nobody
    await longOption.check();
    const on = await autoAssign(page);
    expect(on.body.long_covers).toHaveLength(1);
    await expect(covered).toHaveCount(1);
    await expect(emptySlots).toHaveCount(emptyBefore - 1);
    await expect(page.getByText('עמדה אחת מכוסה במשמרות ארוכות')).toBeVisible();

    await page.getByRole('button', { name: 'בדיקת סידור' }).click();
    await expect(toast(page, 'לא נמצאו הפרות')).toBeVisible();

    // Saved like any schedule: the hours come back, and with them the covered slot
    await page.getByRole('button', { name: 'שמירה', exact: true }).click();
    await confirmDialog(page, 'שמירה');
    await expect(toast(page, 'הסידור נשמר')).toBeVisible();
    await page.reload();
    await expect(covered).toHaveCount(1, { timeout: 30_000 });
    await expect(longOption).not.toBeChecked();

    // Frozen and run again with the option off: the pair still covers the slot
    const longCards = page.locator('td [draggable="true"]').filter({ hasText: '19:00' });
    await expect(longCards).toHaveCount(2);
    for (const card of await longCards.all()) {
        await card.hover();
        await card.getByRole('button', { name: /^הקפאה: / }).click();
    }
    await expect(page.getByText('מוקפא: 2 שיבוצים')).toBeVisible();
    await autoAssign(page);
    await expect(covered).toHaveCount(1);
    await expect(emptySlots).toHaveCount(emptyBefore - 1);

    // One of the two back to its regular hours: the slot is empty again
    const morning = longCards.filter({ hasText: '07:00-19:00' });
    await morning.getByTitle('לחץ לעריכת שעות').click();
    await page.locator('input[type="time"]').nth(1).fill('15:00');
    await page.keyboard.press('Enter');
    await expect(covered).toHaveCount(0);
    await expect(emptySlots).toHaveCount(emptyBefore);
});
