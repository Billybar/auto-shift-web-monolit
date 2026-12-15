import { screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
    applyYalamExport, getYalamPostLinks, getYalamPosts, previewYalamExport, saveYalamPostLinks,
} from '@/api/yalamExport';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testPosition, testShift } from '@/test/fixtures';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { YalamExportItem, YalamExportResult, YalamPost, YalamPostLink } from '@/types';
import ExportToYalamModal from './ExportToYalamModal';

vi.mock('@/api/yalamExport');

const LOCATION = 5;
const WEEK = '2026-12-13';
const MORNING = testShift(1, { name: 'בוקר', location_id: LOCATION });
const EVENING = testShift(2, { name: 'ערב', start_time: '15:00', end_time: '23:00', location_id: LOCATION });
const GUARD = testPosition(7, { name: 'מאבטח', location_id: LOCATION });
const OLD_ROLE = testPosition(8, { name: 'תפקיד ישן', location_id: LOCATION, is_active: false });

const post = (siteId: number, name: string, overrides: Partial<YalamPost> = {}): YalamPost => ({
    site_id: siteId,
    name,
    standard_start: '07:00',
    standard_end: '15:00',
    slots: 1,
    days: [WEEK],
    suggested_shift_id: null,
    ...overrides,
});
// Matches the morning shift's hours; the patrol post matches nothing
const GUARD_POST = post(4001, 'מאבטח 1 בוקר', { slots: 2, suggested_shift_id: MORNING.id });
const PATROL_POST = post(4002, 'סייר קמפוס', { standard_start: '08:00', standard_end: '16:00' });

const link = (siteId: number, siteName: string, shiftId: number, positionId: number | null = null): YalamPostLink => ({
    yalam_site_id: siteId, yalam_site_name: siteName, shift_id: shiftId, position_id: positionId,
});
const GUARD_LINK = link(GUARD_POST.site_id, GUARD_POST.name, MORNING.id);

const item = (employeeName: string, overrides: Partial<YalamExportItem> = {}): YalamExportItem => ({
    employee_id: 1,
    employee_name: employeeName,
    date: WEEK,
    shift_id: MORNING.id,
    yalam_site_id: GUARD_POST.site_id,
    yalam_site_name: GUARD_POST.name,
    start: '07:00',
    end: '15:00',
    yalam_start: null,
    yalam_end: null,
    reason: null,
    detail: '',
    ...overrides,
});

const result = (overrides: Partial<YalamExportResult> = {}): YalamExportResult => ({
    start_of_week: WEEK,
    applied: false,
    added: [],
    updated: [],
    unchanged: [],
    skipped: [],
    yalam_only: [],
    failed: [],
    warnings: [],
    ...overrides,
});

const PREVIEW = result({
    added: [item('דנה')],
    updated: [item('אבי', { yalam_start: '06:45', yalam_end: '15:00' })],
    unchanged: [item('גלית')],
    skipped: [item('רון', { reason: 'no_yalam_code', yalam_site_id: null, yalam_site_name: '' })],
    yalam_only: [item('משה', { employee_id: null, shift_id: null })],
});

const renderModal = () => {
    const onClose = vi.fn();
    const rendered = renderWithProviders(
        <ExportToYalamModal
            locationId={LOCATION}
            weekStart={WEEK}
            shifts={[MORNING, EVENING]}
            positions={[GUARD, OLD_ROLE]}
            onClose={onClose}
        />,
    );
    return { ...rendered, onClose };
};

const shiftSelects = (postName: string) => screen.getAllByRole('combobox', { name: `משמרת לעמדה ${postName}` });
const roleSelects = (postName: string) => screen.getAllByRole('combobox', { name: `תפקיד לעמדה ${postName}` });

describe('ExportToYalamModal', () => {
    beforeEach(() => {
        vi.mocked(getYalamPostLinks).mockResolvedValue([GUARD_LINK]);
        vi.mocked(getYalamPosts).mockResolvedValue([GUARD_POST, PATROL_POST]);
        vi.mocked(saveYalamPostLinks).mockImplementation(async (_location, links) => links);
        vi.mocked(previewYalamExport).mockResolvedValue(PREVIEW);
        vi.mocked(applyYalamExport).mockResolvedValue(result({ applied: true, added: PREVIEW.added, updated: PREVIEW.updated }));
    });

    describe('the post links', () => {
        beforeEach(() => {
            vi.mocked(getYalamPostLinks).mockResolvedValue([]);
        });

        it('come first while none are saved, with the shift whose hours match each post', async () => {
            renderModal();

            expect(await screen.findByText('מאבטח 1 בוקר')).toBeInTheDocument();
            expect(getYalamPosts).toHaveBeenCalledWith(LOCATION, WEEK);
            expect(shiftSelects(GUARD_POST.name)[0]).toHaveValue(String(MORNING.id));
            expect(shiftSelects(PATROL_POST.name)[0]).toHaveValue('');
            // A role only goes with a shift
            expect(roleSelects(PATROL_POST.name)[0]).toBeDisabled();
            expect(previewYalamExport).not.toHaveBeenCalled();
        });

        it('are saved, then the preview runs', async () => {
            const { user } = renderModal();
            await screen.findByText('מאבטח 1 בוקר');

            // Archived roles aren't offered
            expect(within(roleSelects(GUARD_POST.name)[0]).queryByRole('option', { name: OLD_ROLE.name })).not.toBeInTheDocument();
            await user.selectOptions(roleSelects(GUARD_POST.name)[0], String(GUARD.id));
            await user.click(screen.getByRole('button', { name: 'שמירה והמשך' }));

            expect(saveYalamPostLinks).toHaveBeenCalledWith(LOCATION, [link(GUARD_POST.site_id, GUARD_POST.name, MORNING.id, GUARD.id)]);
            expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
            expect(previewYalamExport).toHaveBeenCalledWith(LOCATION, WEEK);
        });

        it('let a post hold several shifts, and drop one', async () => {
            const { user } = renderModal();
            await screen.findByText('סייר קמפוס');

            // The patrol post: morning and evening
            const patrolRow = screen.getByText('סייר קמפוס').closest('li')!;
            await user.selectOptions(shiftSelects(PATROL_POST.name)[0], String(MORNING.id));
            await user.click(within(patrolRow).getByRole('button', { name: 'משמרת נוספת לעמדה' }));
            await user.selectOptions(shiftSelects(PATROL_POST.name)[1], String(EVENING.id));
            // The guard post: nothing after all
            await user.click(within(screen.getByText('מאבטח 1 בוקר').closest('li')!).getByRole('button', { name: 'משמרת נוספת לעמדה' }));
            await user.click(screen.getAllByRole('button', { name: 'הסרת המשמרת מהעמדה' })[0]);
            await user.selectOptions(shiftSelects(GUARD_POST.name)[0], '');
            await user.click(screen.getByRole('button', { name: 'שמירה והמשך' }));

            await waitFor(() => expect(saveYalamPostLinks).toHaveBeenCalledWith(LOCATION, [
                link(PATROL_POST.site_id, PATROL_POST.name, MORNING.id),
                link(PATROL_POST.site_id, PATROL_POST.name, EVENING.id),
            ]));
        });

        it('clears the role when the shift is removed', async () => {
            const { user } = renderModal();
            await screen.findByText('מאבטח 1 בוקר');

            await user.selectOptions(roleSelects(GUARD_POST.name)[0], String(GUARD.id));
            await user.selectOptions(shiftSelects(GUARD_POST.name)[0], '');

            expect(roleSelects(GUARD_POST.name)[0]).toHaveValue('');
            expect(roleSelects(GUARD_POST.name)[0]).toBeDisabled();
        });

        it('explain a failed save and stay', async () => {
            vi.mocked(saveYalamPostLinks).mockRejectedValue(apiError(422));
            const { user } = renderModal();
            await screen.findByText('מאבטח 1 בוקר');

            await user.click(screen.getByRole('button', { name: 'שמירה והמשך' }));

            expect(await screen.findByText('שמירת השיוך נכשלה')).toBeInTheDocument();
            expect(previewYalamExport).not.toHaveBeenCalled();
        });

        it('say when the Yalam unit has no posts that week', async () => {
            vi.mocked(getYalamPosts).mockResolvedValue([]);
            renderModal();

            expect(await screen.findByText('אין עמדות ב-Yalam')).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'שמירה והמשך' })).toBeDisabled();
        });

        it("show a failed load of Yalam's posts, and retry it", async () => {
            vi.mocked(getYalamPosts).mockRejectedValueOnce(apiError(502, 'external_fetch_failed'));
            const { user } = renderModal();

            expect(await screen.findByText('טעינת העמדות מ-Yalam נכשלה')).toBeInTheDocument();
            await user.click(screen.getByRole('button', { name: 'נסה שוב' }));

            expect(await screen.findByText('מאבטח 1 בוקר')).toBeInTheDocument();
            expect(getYalamPosts).toHaveBeenCalledTimes(2);
        });

        it('cancel closes the dialog', async () => {
            const { user, onClose } = renderModal();
            await screen.findByText('מאבטח 1 בוקר');

            await user.click(screen.getByRole('button', { name: 'ביטול' }));

            expect(onClose).toHaveBeenCalled();
        });
    });

    describe('with saved links', () => {
        it('starts at the preview, listing what changes and what not', async () => {
            renderModal();

            expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
            expect(screen.getByText('יעודכנו: 1')).toBeInTheDocument();
            expect(screen.getByText('ללא שינוי: 1')).toBeInTheDocument();
            expect(getYalamPosts).not.toHaveBeenCalled();

            const added = screen.getByRole('region', { name: 'יתווספו ב-Yalam' });
            expect(added).toHaveTextContent(/דנה · .+ · מאבטח 1 בוקר · 07:00–15:00/);
            expect(screen.getByRole('region', { name: 'יעודכנו ב-Yalam' })).toHaveTextContent('כעת ב-Yalam: 06:45–15:00');
            expect(screen.getByText('1 משמרות לא ייוצאו').closest('[role="alert"]'))
                .toHaveTextContent(/רון · .+ · לעובד אין מזהה Yalam בכרטיס העובד/);
            expect(screen.getByText('1 משמרות קיימות רק ב-Yalam').closest('[role="status"]')).toHaveTextContent('משה');
        });

        it('exports, says so and closes', async () => {
            const { user, onClose } = renderModal();
            await screen.findByText('יתווספו: 1');

            await user.click(screen.getByRole('button', { name: 'ייצוא ל-Yalam' }));

            await waitFor(() => expect(onClose).toHaveBeenCalled());
            expect(applyYalamExport).toHaveBeenCalledWith(LOCATION, WEEK);
            expect(notify.success).toHaveBeenCalledWith('הסידור יוצא ל-Yalam', expect.stringContaining('נוספו: 1 · עודכנו: 1'));
        });

        it('has nothing to export when Yalam already matches', async () => {
            vi.mocked(previewYalamExport).mockResolvedValue(result({ unchanged: [item('גלית')] }));
            renderModal();

            expect(await screen.findByText('אין מה לייצא')).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'ייצוא ל-Yalam' })).toBeDisabled();
        });

        it("keeps an export that needs explaining on screen, and goes back to Yalam's state", async () => {
            vi.mocked(applyYalamExport).mockResolvedValue(result({
                applied: true,
                added: [item('דנה')],
                failed: [item('אבי')],
                warnings: [item('גלית', { detail: 'לעובד משמרת נוספת ביום זה' })],
                skipped: [item('רון', { reason: 'absent' })],
            }));
            const { user, onClose } = renderModal();
            await screen.findByText('יתווספו: 1');

            await user.click(screen.getByRole('button', { name: 'ייצוא ל-Yalam' }));

            expect(await screen.findByText('1 משמרות נשמרו ב-Yalam')).toBeInTheDocument();
            expect(screen.getByText('1 משמרות לא נשמרו ב-Yalam').closest('[role="alert"]')).toHaveTextContent('אבי');
            expect(screen.getByText('1 משמרות לא נשלחו: העובד נעדר').closest('[role="alert"]')).toHaveTextContent('רון');
            expect(screen.getByText('1 משמרות נשמרו עם אזהרה של Yalam').closest('[role="alert"]'))
                .toHaveTextContent('לעובד משמרת נוספת ביום זה');
            expect(onClose).not.toHaveBeenCalled();
            expect(notify.success).not.toHaveBeenCalled();

            await user.click(screen.getByRole('button', { name: 'חזרה לתצוגה המקדימה' }));

            expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
            expect(previewYalamExport).toHaveBeenCalledTimes(2);
        });

        it('shows a failed export in the dialog', async () => {
            vi.mocked(applyYalamExport).mockRejectedValue(apiError(429, 'external_rate_limited'));
            const { user, onClose } = renderModal();
            await screen.findByText('יתווספו: 1');

            await user.click(screen.getByRole('button', { name: 'ייצוא ל-Yalam' }));

            expect(await screen.findByText('הייצוא נכשל')).toBeInTheDocument();
            expect(screen.getByText(/בוצעו יותר מדי התחברויות ל-Yalam/)).toBeInTheDocument();
            expect(onClose).not.toHaveBeenCalled();
        });

        it('points a missing Yalam login to the constraints import, and retries', async () => {
            vi.mocked(previewYalamExport).mockRejectedValueOnce(apiError(409, 'external_account_missing'));
            const { user } = renderModal();

            expect(await screen.findByText('הבדיקה מול Yalam נכשלה')).toBeInTheDocument();
            expect(screen.getByText(/אין חשבון Yalam שמור/)).toBeInTheDocument();
            expect(screen.getByText(/ייבוא אילוצים ← סנכרון מ-Yalam/)).toBeInTheDocument();

            await user.click(screen.getByRole('button', { name: 'נסה שוב' }));

            expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
        });

        it('edits the links, keeping those of posts Yalam lists no more', async () => {
            const GONE_LINK = link(9999, 'עמדה שנסגרה', EVENING.id);
            vi.mocked(getYalamPostLinks).mockResolvedValue([GONE_LINK, link(GUARD_POST.site_id, GUARD_POST.name, MORNING.id, GUARD.id)]);
            const { user } = renderModal();
            await screen.findByText('יתווספו: 1');

            await user.click(screen.getByRole('button', { name: 'עריכת שיוך עמדות' }));

            await screen.findByText('מאבטח 1 בוקר');
            // The saved link, not the suggestion
            expect(shiftSelects(GUARD_POST.name)[0]).toHaveValue(String(MORNING.id));
            expect(roleSelects(GUARD_POST.name)[0]).toHaveValue(String(GUARD.id));
            await user.click(screen.getByRole('button', { name: 'שמירה והמשך' }));

            await waitFor(() => expect(saveYalamPostLinks).toHaveBeenCalledWith(LOCATION, [
                GONE_LINK,
                link(GUARD_POST.site_id, GUARD_POST.name, MORNING.id, GUARD.id),
            ]));
            expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
        });

        it('remembers a post that was left out, instead of suggesting its shift again', async () => {
            // Only the patrol post is linked; the guard post has a suggestion the user turned down
            const PATROL_LINK = link(PATROL_POST.site_id, PATROL_POST.name, EVENING.id);
            vi.mocked(getYalamPostLinks).mockResolvedValue([PATROL_LINK]);
            const { user } = renderModal();
            await screen.findByText('יתווספו: 1');

            await user.click(screen.getByRole('button', { name: 'עריכת שיוך עמדות' }));
            await screen.findByText('מאבטח 1 בוקר');

            expect(shiftSelects(GUARD_POST.name)[0]).toHaveValue('');
            // Saving again without touching it doesn't link it either
            await user.click(screen.getByRole('button', { name: 'שמירה והמשך' }));
            await waitFor(() => expect(saveYalamPostLinks).toHaveBeenCalledWith(LOCATION, [PATROL_LINK]));
        });

        it('goes back from the links to the preview without saving', async () => {
            const { user } = renderModal();
            await screen.findByText('יתווספו: 1');
            await user.click(screen.getByRole('button', { name: 'עריכת שיוך עמדות' }));
            await screen.findByText('מאבטח 1 בוקר');

            await user.click(screen.getByRole('button', { name: 'חזרה' }));

            expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
            expect(saveYalamPostLinks).not.toHaveBeenCalled();
            // Nothing changed, so Yalam isn't read again
            expect(previewYalamExport).toHaveBeenCalledTimes(1);
        });

        it('offers the links when the preview failed', async () => {
            vi.mocked(previewYalamExport).mockRejectedValue(apiError(502, 'external_fetch_failed'));
            const { user } = renderModal();
            await screen.findByText('הבדיקה מול Yalam נכשלה');

            await user.click(screen.getByRole('button', { name: 'עריכת שיוך עמדות' }));

            expect(await screen.findByText('מאבטח 1 בוקר')).toBeInTheDocument();
        });
    });

    it('shows a failed load of the links, and retries it', async () => {
        vi.mocked(getYalamPostLinks).mockRejectedValueOnce(apiError(500));
        const { user } = renderModal();

        expect(await screen.findByText('טעינת שיוך העמדות נכשלה')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'נסה שוב' }));

        expect(await screen.findByText('יתווספו: 1')).toBeInTheDocument();
    });
});
