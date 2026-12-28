import type { Page } from '@playwright/test';
import { expect, navigateTo, switchToEmployee, test, toast } from './fixtures';

// The grid's day cells; the first cell of each row is its label, not a button
const gridCells = (page: Page) => page.locator('tbody td button');

/** Opens the employee's constraints page and waits until the board can be edited. */
async function openConstraints(page: Page) {
    await navigateTo(page, 'אילוצים');
    await expect(page.getByRole('button', { name: 'שמור אילוצים' })).toBeEnabled();
}

test.describe("the employee's constraints", () => {
    test.beforeEach(async ({ managerPage: page }) => {
        await switchToEmployee(page);
        await openConstraints(page);
    });

    test('a "cannot work" mark and a note are saved for the week', async ({ managerPage: page }) => {
        // The seeded week already has marks: pick the first free cell
        const labels = await gridCells(page).allTextContents();
        const index = labels.indexOf('פנוי');
        expect(index).toBeGreaterThanOrEqual(0);

        await gridCells(page).nth(index).click();
        await expect(gridCells(page).nth(index)).toHaveText('X לא יכול');
        await page.getByLabel('הערות לשבוע זה:').fill('יש לי מבחן ביום רביעי');

        await page.getByRole('button', { name: 'שמור אילוצים' }).click();
        await expect(toast(page, 'האילוצים נשמרו')).toBeVisible();

        await page.reload();
        await expect(page.getByRole('button', { name: 'שמור אילוצים' })).toBeEnabled({ timeout: 30_000 });
        await expect(gridCells(page).nth(index)).toHaveText('X לא יכול');
        await expect(page.getByLabel('הערות לשבוע זה:')).toHaveValue('יש לי מבחן ביום רביעי');
    });

    test('a preferred shift can also be marked as a long one, and both marks are saved', async ({ managerPage: page }) => {
        // Three free cells: the first will be preferred and long, the second only long, the third can't work
        const labels = await gridCells(page).allTextContents();
        const free = labels.flatMap((label, index) => (label === 'פנוי' ? [index] : []));
        expect(free.length).toBeGreaterThanOrEqual(3);
        const [both, onlyLong, blocked] = free.map((index) => gridCells(page).nth(index));
        const longMode = page.getByRole('button', { name: 'משמרת ארוכה', exact: true });

        await both.click();
        await both.click();
        await expect(both).toHaveText('♥ מעדיף');
        await blocked.click();

        await longMode.click();
        await both.click();
        await onlyLong.click();
        await expect(both).toHaveText('♥ + ארוכה');
        await expect(onlyLong).toHaveText('ארוכה');
        await expect(blocked).toBeDisabled();

        await page.getByRole('button', { name: 'שמור אילוצים' }).click();
        await expect(toast(page, 'האילוצים נשמרו')).toBeVisible();

        await page.reload();
        await expect(page.getByRole('button', { name: 'שמור אילוצים' })).toBeEnabled({ timeout: 30_000 });
        await expect(both).toHaveText('♥ + ארוכה');
        await expect(onlyLong).toHaveText('ארוכה');
        // The board opens on the constraints again
        await expect(longMode).toHaveAttribute('aria-pressed', 'false');
    });

    test('the fixed constraints tab shows the seeded default week', async ({ managerPage: page }) => {
        await page.getByRole('tab', { name: 'אילוצים קבועים' }).click();
        await expect(page.getByRole('button', { name: 'שמור אילוצים קבועים' })).toBeEnabled();
        await expect(page.getByText('האילוצים הקבועים ממלאים כל שבוע שעוד לא נשמר.', { exact: false })).toBeVisible();

        // The first employee's default week: cannot work one Sunday shift, prefers one Tuesday shift
        const rows = page.locator('tbody tr');
        await expect(gridCells(page).filter({ hasText: 'X לא יכול' })).toHaveCount(1);
        await expect(gridCells(page).filter({ hasText: '♥ מעדיף' })).toHaveCount(1);
        // Column 2 is Sunday (column 1 is the row label), column 4 is Tuesday
        await expect(rows.locator('td:nth-child(2) button', { hasText: 'X לא יכול' })).toHaveCount(1);
        await expect(rows.locator('td:nth-child(4) button', { hasText: '♥ מעדיף' })).toHaveCount(1);
    });

    // Wide: the page scrolls around the grid. Narrow: the grid scrolls by itself
    for (const { scroller, ...viewport } of [
        { width: 1280, height: 420, scroller: 'main' },
        { width: 600, height: 300, scroller: 'div:has(> table)' },
    ]) {
        test(`the days row stays in view while scrolling (${viewport.width}px wide)`, async ({ managerPage: page }) => {
            await page.setViewportSize(viewport);
            const header = page.locator('thead');
            const firstRow = page.locator('tbody tr').first();

            await header.scrollIntoViewIfNeeded();
            await page.locator(scroller).evaluate((element) => { element.scrollTop = element.scrollHeight; });

            // The first row went under the header, which is still on screen
            // (a narrow screen cuts about a quarter of the header's width, hence the ratio)
            await expect(header).toBeInViewport({ ratio: 0.7 });
            const headerBox = (await header.boundingBox())!;
            const rowBox = (await firstRow.boundingBox())!;
            expect(rowBox.y).toBeLessThan(headerBox.y + headerBox.height - 1);
        });
    }
});
