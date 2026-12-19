import { screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getConstraintGroups } from '@/api/constraintGroups';
import { getDemandTemplate, getLocationRules, updateLocationRules } from '@/api/locations';
import { getPositions } from '@/api/positions';
import { getShiftDefinitions } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testConstraintGroup, testPosition, testShift } from '@/test/fixtures';
import { renderWithProviders } from '@/test/renderWithProviders';
import LocationSettingsPage from './LocationSettingsPage';

vi.mock('@/api/positions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/positions')>()),
    getPositions: vi.fn(),
}));

vi.mock('@/api/locations', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/locations')>()),
    getDemandTemplate: vi.fn(),
    getLocationRules: vi.fn(),
    updateLocationRules: vi.fn(),
}));

vi.mock('@/api/shiftDefinitions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/shiftDefinitions')>()),
    getShiftDefinitions: vi.fn(),
}));

vi.mock('@/api/constraintGroups', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraintGroups')>()),
    getConstraintGroups: vi.fn(),
}));

describe('LocationSettingsPage', () => {
    beforeEach(() => {
        vi.mocked(getPositions).mockResolvedValue([testPosition(1)]);
        vi.mocked(getDemandTemplate).mockResolvedValue({ location_id: 1, cells: [] });
        vi.mocked(getShiftDefinitions).mockResolvedValue([testShift(1)]);
        vi.mocked(getConstraintGroups).mockResolvedValue([testConstraintGroup(1, { name: 'שורת בוקר' })]);
        vi.mocked(getLocationRules).mockResolvedValue({ id: 1, location_id: 1, work_streak_scope: 'rolling', limit_weekend_streak: false });
        vi.mocked(updateLocationRules).mockImplementation(async (locationId, rules) => ({
            id: 1, location_id: locationId, work_streak_scope: rules.work_streak_scope ?? 'rolling',
            limit_weekend_streak: rules.limit_weekend_streak ?? false,
        }));
    });

    it('asks for a location first', () => {
        renderWithProviders(<LocationSettingsPage />, { locationId: '' });

        expect(screen.getByText('בחר אתר בתפריט העליון כדי לערוך את ההגדרות שלו')).toBeInTheDocument();
        expect(getPositions).not.toHaveBeenCalled();
    });

    it('shows a failed load in place of the tabs, with a retry', async () => {
        vi.mocked(getPositions).mockRejectedValue(apiError(500));
        const { user } = renderWithProviders(<LocationSettingsPage />);

        expect(await screen.findByText('טעינת התפקידים נכשלה')).toBeInTheDocument();
        expect(screen.queryByRole('tab')).not.toBeInTheDocument();

        vi.mocked(getPositions).mockResolvedValue([testPosition(1)]);
        await user.click(screen.getByRole('button', { name: 'נסה שוב' }));

        expect(await screen.findByRole('tab', { name: 'תפקידים' })).toBeInTheDocument();
    });

    it('opens on the roles tab', async () => {
        renderWithProviders(<LocationSettingsPage />);

        expect(await screen.findByDisplayValue('role 1')).toBeInTheDocument();
        expect(screen.getByRole('tab', { name: 'תפקידים' })).toHaveAttribute('aria-selected', 'true');
        expect(getPositions).toHaveBeenCalledWith(1, true);
    });

    it('shows the weekly template and the board rows in their tabs', async () => {
        const { user } = renderWithProviders(<LocationSettingsPage />);
        await screen.findByDisplayValue('role 1');

        await user.click(screen.getByRole('tab', { name: 'תקן שבועי' }));
        expect(await screen.findByRole('button', { name: 'הוספה: בוקר, role 1, ראשון' })).toBeInTheDocument();

        await user.click(screen.getByRole('tab', { name: 'שורות בלוח האילוצים' }));
        expect(await screen.findByDisplayValue('שורת בוקר')).toBeInTheDocument();
    });

    it('edits the scheduling rules in their own tab', async () => {
        const { user } = renderWithProviders(<LocationSettingsPage />);

        await user.click(await screen.findByRole('tab', { name: 'כללי שיבוץ' }));
        const streak = await screen.findByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)');
        expect(streak).toHaveValue('rolling');
        expect(screen.getByRole('button', { name: 'שמירה' })).toBeDisabled();

        await user.selectOptions(streak, 'week');
        expect(screen.getByText(/נספרים רק ימי השבוע הנוכחי/)).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'שמירה' }));

        await waitFor(() => expect(notify.success).toHaveBeenCalledWith('כללי השיבוץ נשמרו'));
        expect(updateLocationRules).toHaveBeenCalledWith(1, { work_streak_scope: 'week', limit_weekend_streak: false });
        expect(screen.getByRole('button', { name: 'שמירה' })).toBeDisabled();
    });

    it('turns on the weekend limit', async () => {
        const { user } = renderWithProviders(<LocationSettingsPage />);

        await user.click(await screen.findByRole('tab', { name: 'כללי שיבוץ' }));
        const weekends = await screen.findByLabelText('הגבלת רצף 4 משמרות שבת');
        expect(weekends).toHaveValue('off');
        expect(screen.getByText(/שישי ערב ולילה, שבת בוקר וערב/)).toBeInTheDocument();

        await user.selectOptions(weekends, 'עד 3 משמרות שבת ברצף');
        await user.click(screen.getByRole('button', { name: 'שמירה' }));

        await waitFor(() => expect(updateLocationRules).toHaveBeenCalledWith(1, {
            work_streak_scope: 'rolling', limit_weekend_streak: true,
        }));
        expect(await screen.findByLabelText('הגבלת רצף 4 משמרות שבת')).toHaveValue('on');
    });

    it('drops unsaved rule edits on cancel', async () => {
        const { user } = renderWithProviders(<LocationSettingsPage />);

        await user.click(await screen.findByRole('tab', { name: 'כללי שיבוץ' }));
        const streak = await screen.findByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)');
        await user.selectOptions(streak, 'week');
        await user.click(screen.getByRole('button', { name: 'ביטול שינויים' }));

        expect(streak).toHaveValue('rolling');
        expect(updateLocationRules).not.toHaveBeenCalled();
    });

    it('shows a failed rules load with a retry', async () => {
        vi.mocked(getLocationRules).mockRejectedValue(apiError(500));
        const { user } = renderWithProviders(<LocationSettingsPage />);

        await user.click(await screen.findByRole('tab', { name: 'כללי שיבוץ' }));
        expect(await screen.findByText('טעינת כללי השיבוץ נכשלה', {}, { timeout: 4000 })).toBeInTheDocument();

        vi.mocked(getLocationRules).mockResolvedValue({ id: 1, location_id: 1, work_streak_scope: 'week', limit_weekend_streak: false });
        await user.click(screen.getByRole('button', { name: 'נסה שוב' }));

        expect(await screen.findByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)')).toHaveValue('week');
    });
});
