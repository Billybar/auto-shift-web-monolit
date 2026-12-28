import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
    checkSchedule, generateAutoSchedule, getAssignments, getSchedulePublication, saveAssignments, setSchedulePublication,
} from '@/api/assignments';
import { getConstraintGroups } from '@/api/constraintGroups';
import { getDemoStatus } from '@/api/demo';
import { getYalamPostLinks, previewYalamExport } from '@/api/yalamExport';
import { getConstraintSubmissionStatus, getDefaultConstraints, getEmployeeConstraints } from '@/api/constraints';
import { getEmployeesByLocation } from '@/api/employees';
import { logError } from '@/api/errors';
import { getYalamUnits } from '@/api/externalAccounts';
import {
    getLocationRules, getLocationWeights, setLocationYalamUnit, updateLocationRules, updateLocationWeights,
} from '@/api/locations';
import { getPositions } from '@/api/positions';
import { getScheduleCopies, loadScheduleCopy } from '@/api/scheduleCopies';
import { getShiftDefinitions, getWeeklyDemand, updateShiftDefinition } from '@/api/shiftDefinitions';
import { notify } from '@/lib/notify';
import { apiError } from '@/test/apiErrors';
import { testConstraintGroup, testEmployee, testLocation, testPosition, testShift, testUser } from '@/test/fixtures';
import { renderWithProviders } from '@/test/renderWithProviders';
import { UserRole } from '@/types';
import type { Assignment, LocationWeights, ScheduleCheckWarning, ScheduleViolation } from '@/types';
import SchedulePage from './SchedulePage';

// queries.ts reads these modules' fetchers, so whatever the page doesn't call stays real
vi.mock('@/api/assignments', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/assignments')>()),
    getAssignments: vi.fn(),
    generateAutoSchedule: vi.fn(),
    saveAssignments: vi.fn(),
    checkSchedule: vi.fn(),
    getSchedulePublication: vi.fn(),
    setSchedulePublication: vi.fn(),
}));
vi.mock('@/api/shiftDefinitions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/shiftDefinitions')>()),
    getShiftDefinitions: vi.fn(),
    getWeeklyDemand: vi.fn(),
    updateShiftDefinition: vi.fn(),
}));
vi.mock('@/api/positions', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/positions')>()),
    getPositions: vi.fn(),
}));
vi.mock('@/api/employees', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/employees')>()),
    getEmployeesByLocation: vi.fn(),
}));
vi.mock('@/api/locations', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/locations')>()),
    getLocationWeights: vi.fn(),
    updateLocationWeights: vi.fn(),
    getLocationRules: vi.fn(),
    updateLocationRules: vi.fn(),
    setLocationYalamUnit: vi.fn(),
}));
vi.mock('@/api/constraints', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraints')>()),
    getConstraintSubmissionStatus: vi.fn(),
    // The constraints popup's board
    getEmployeeConstraints: vi.fn(),
    getDefaultConstraints: vi.fn(),
}));
vi.mock('@/api/yalamExport');
vi.mock('@/api/externalAccounts');
vi.mock('@/api/scheduleCopies');
vi.mock('@/api/demo', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/demo')>()),
    getDemoStatus: vi.fn(),
}));
vi.mock('@/api/constraintGroups', async (importOriginal) => ({
    ...(await importOriginal<typeof import('@/api/constraintGroups')>()),
    getConstraintGroups: vi.fn(),
}));

const LOCATION = 3;
const GUARD = testPosition(5, { name: 'מאבטח', location_id: LOCATION });
const MORNING = testShift(1, { location_id: LOCATION });
const DANA = testEmployee(9, { location_id: LOCATION, position_ids: [GUARD.id], primary_position_id: GUARD.id });

/** The week's one saved assignment. */
const savedShift = (date: string): Assignment => ({ employee_id: DANA.id, shift_id: MORNING.id, position_id: GUARD.id, date });

const WEIGHTS: LocationWeights = {
    target_shifts: 1, rest_gap: 2, two_rest_gaps: 3, consecutive_nights: 4, two_consecutive_nights: 5,
    max_nights: 6, max_mornings: 7, max_evenings: 8, min_nights: 9, min_mornings: 10, min_evenings: 11,
    secondary_position: 12, prefer_to: 13, weekend_fairness: 14, other_position: 15, position_fairness: 16,
};

const MAX_SHIFTS: ScheduleViolation = { code: 'max_shifts', employee_id: DANA.id, cells: [], count: 7, limit: 6 };
const MIN_SHIFTS: ScheduleCheckWarning = { code: 'min_shifts', employee_id: DANA.id, cells: [], count: 1, limit: 3 };

const setPublished = (isPublished: boolean) => vi.mocked(getSchedulePublication).mockImplementation(async (locationId, week) => ({
    location_id: locationId, week_start_date: week, is_published: isPublished,
}));

// The location's Yalam unit, which the export to Yalam needs
const WITH_YALAM_UNIT = { yalam_customer_id: 1021, yalam_branch_id: 1276, yalam_comp_id: 18496 };

const renderPage = (role: UserRole = UserRole.SCHEDULER, options: Parameters<typeof renderWithProviders>[1] = {}) =>
    renderWithProviders(<SchedulePage />, { user: testUser(role), locations: [testLocation(LOCATION, WITH_YALAM_UNIT)], ...options });

/** The week on screen and what the page loaded for it. */
const loadedWeek = () => {
    const [, startDate, endDate] = vi.mocked(getAssignments).mock.calls.find(([, start, end]) => start !== end)!;
    return { startDate, endDate, assignments: [savedShift(startDate)] };
};

/** Opens the confirm dialog of a toolbar action, once the board has loaded. */
const openConfirm = async (user: ReturnType<typeof renderPage>['user'], action: string) => {
    await user.click(await screen.findByRole('button', { name: action }));
    return screen.findByRole('alertdialog');
};

/** Opens the export menu and picks the system. */
const chooseExport = async (user: ReturnType<typeof renderPage>['user'], system: string) => {
    await user.click(await screen.findByRole('button', { name: 'ייצוא' }));
    await user.click(await screen.findByRole('menuitem', { name: system }));
};

describe('SchedulePage', () => {
    beforeEach(() => {
        vi.mocked(getShiftDefinitions).mockResolvedValue([MORNING]);
        vi.mocked(getPositions).mockResolvedValue([GUARD]);
        vi.mocked(getEmployeesByLocation).mockResolvedValue([DANA]);
        // The week has one shift; the Saturday before it is empty
        vi.mocked(getAssignments).mockImplementation(async (_location, start, end) => (start === end ? [] : [savedShift(start)]));
        vi.mocked(getWeeklyDemand).mockResolvedValue([]);
        vi.mocked(getLocationWeights).mockResolvedValue(WEIGHTS);
        vi.mocked(updateLocationWeights).mockImplementation(async (_location, weights) => weights);
        vi.mocked(getLocationRules).mockResolvedValue({ id: 1, location_id: LOCATION, work_streak_scope: 'rolling', limit_weekend_streak: false });
        vi.mocked(updateLocationRules).mockImplementation(async (location, rules) => ({
            id: 1, location_id: location, work_streak_scope: rules.work_streak_scope ?? 'rolling',
            limit_weekend_streak: rules.limit_weekend_streak ?? false,
        }));
        vi.mocked(getEmployeeConstraints).mockResolvedValue({ constraints: [], note: null, uses_defaults: false, long_shifts: [] });
        vi.mocked(getDefaultConstraints).mockResolvedValue({ employee_id: DANA.id, constraints: [], long_shifts: [] });
        vi.mocked(getConstraintGroups).mockResolvedValue([testConstraintGroup(MORNING.id, { location_id: LOCATION })]);
        vi.mocked(getConstraintSubmissionStatus).mockResolvedValue({ week_start: '', pending_employee_ids: [] });
        setPublished(false);
        vi.mocked(saveAssignments).mockResolvedValue({ added: 1, updated: 0, removed: 0, unchanged: 2 });
        vi.mocked(checkSchedule).mockResolvedValue({ violations: [], warnings: [] });
        vi.mocked(getDemoStatus).mockResolvedValue({ enabled: false, sandbox_ttl_hours: 0 });
        vi.mocked(getScheduleCopies).mockResolvedValue([]);
        vi.mocked(getYalamPostLinks).mockResolvedValue([]);
        vi.mocked(getYalamUnits).mockResolvedValue([{
            customer_id: 1, branch_id: 2, comp_id: 3, customer_name: 'לקוח', branch_name: 'סניף', comp_name: 'יחידה',
        }]);
        vi.mocked(setLocationYalamUnit).mockResolvedValue(testLocation(LOCATION));
        vi.mocked(previewYalamExport).mockResolvedValue({
            start_of_week: '', applied: false, added: [], updated: [], unchanged: [], skipped: [], yalam_only: [], failed: [], warnings: [], linked_posts: 1,
        });
        vi.mocked(setSchedulePublication).mockImplementation(async (locationId, week, isPublished) => ({
            location_id: locationId, week_start_date: week, is_published: isPublished,
        }));
    });

    describe('save', () => {
        it('saves the board as a draft once confirmed, and reports what changed', async () => {
            const { user } = renderPage();

            const dialog = await openConfirm(user, 'שמירה');
            expect(dialog).toHaveAccessibleName('לשמור את השינויים כטיוטה?');
            expect(dialog).toHaveTextContent('העובדים לא יראו אותו עד שיפורסם');
            await user.click(within(dialog).getByRole('button', { name: 'שמירה' }));

            const { startDate, endDate, assignments } = loadedWeek();
            await waitFor(() => expect(notify.success).toHaveBeenCalledWith('הסידור נשמר', 'נוספו: 1 · עודכנו: 0 · הוסרו: 0 · ללא שינוי: 2'));
            expect(saveAssignments).toHaveBeenCalledWith(LOCATION, startDate, endDate, assignments);
        });

        it('warns that a published week changes for the employees at once', async () => {
            setPublished(true);
            const { user } = renderPage();

            const dialog = await openConfirm(user, 'שמירה');

            expect(dialog).toHaveAccessibleName('לשמור את השינויים?');
            expect(dialog).toHaveTextContent('השבוע כבר מפורסם');
        });

        it('saves nothing when cancelled', async () => {
            const { user } = renderPage();

            await user.click(within(await openConfirm(user, 'שמירה')).getByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
            expect(saveAssignments).not.toHaveBeenCalled();
        });

        it('reports a failed save with a toast', async () => {
            const error = apiError(409, 'schedule_concurrent_edit');
            vi.mocked(saveAssignments).mockRejectedValue(error);
            const { user } = renderPage();

            await user.click(within(await openConfirm(user, 'שמירה')).getByRole('button', { name: 'שמירה' }));

            await waitFor(() => expect(notify.error).toHaveBeenCalledWith(error, 'שמירת הסידור נכשלה'));
            expect(notify.success).not.toHaveBeenCalled();
        });
    });

    describe('publish', () => {
        it('checks the board, then saves it without a toast and publishes it', async () => {
            const { user } = renderPage();

            const dialog = await openConfirm(user, 'פרסום');
            expect(dialog).toHaveAccessibleName('לפרסם את הסידור?');
            await user.click(within(dialog).getByRole('button', { name: 'פרסום' }));

            const { startDate, endDate, assignments } = loadedWeek();
            await waitFor(() => expect(notify.success).toHaveBeenCalledWith('הסידור פורסם לעובדים'));
            expect(checkSchedule).toHaveBeenCalledWith(LOCATION, startDate, assignments);
            expect(saveAssignments).toHaveBeenCalledWith(LOCATION, startDate, endDate, assignments);
            expect(setSchedulePublication).toHaveBeenCalledWith(LOCATION, startDate, true);
            expect(notify.success).not.toHaveBeenCalledWith('הסידור נשמר', expect.anything());
            expect(await screen.findByText('פורסם')).toBeInTheDocument();
        });

        it('names the broken rules before publishing anyway', async () => {
            vi.mocked(checkSchedule).mockResolvedValue({ violations: [MAX_SHIFTS], warnings: [] });
            const { user } = renderPage();

            const dialog = await openConfirm(user, 'פרסום');
            expect(dialog).toHaveAccessibleName('לפרסם למרות ההפרות?');
            expect(dialog).toHaveTextContent('נמצאו 1 הפרות של כללים קשיחים');
            await user.click(within(dialog).getByRole('button', { name: 'פרסום בכל זאת' }));

            await waitFor(() => expect(setSchedulePublication).toHaveBeenCalledWith(LOCATION, loadedWeek().startDate, true));
        });

        it('saves and publishes nothing when cancelled', async () => {
            const { user } = renderPage();

            await user.click(within(await openConfirm(user, 'פרסום')).getByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
            expect(saveAssignments).not.toHaveBeenCalled();
            expect(setSchedulePublication).not.toHaveBeenCalled();
        });

        it("doesn't publish a board that failed to save", async () => {
            const error = apiError(500);
            vi.mocked(saveAssignments).mockRejectedValue(error);
            const { user } = renderPage();

            await user.click(within(await openConfirm(user, 'פרסום')).getByRole('button', { name: 'פרסום' }));

            await waitFor(() => expect(notify.error).toHaveBeenCalledWith(error, 'שמירת הסידור נכשלה'));
            expect(setSchedulePublication).not.toHaveBeenCalled();
        });
    });

    describe('saved copies', () => {
        const NOA = testEmployee(10, { location_id: LOCATION, position_ids: [GUARD.id], primary_position_id: GUARD.id });
        const COPY = { id: 4, slot: 1, name: 'לפני', created_at: '2026-12-10T10:00:00Z', created_by_name: 'דנה לוי' };
        /** Noa's shift, where the saved week has Dana's. */
        const copiedShift = (): Assignment => ({ ...savedShift(loadedWeek().startDate), employee_id: NOA.id });

        beforeEach(() => {
            vi.mocked(getEmployeesByLocation).mockResolvedValue([DANA, NOA]);
            vi.mocked(getScheduleCopies).mockResolvedValue([COPY]);
            vi.mocked(loadScheduleCopy).mockImplementation(async () => ({ assignments: [copiedShift()], skipped: [] }));
        });

        const openCopies = async (user: ReturnType<typeof renderPage>['user']) => {
            await user.click(await screen.findByRole('button', { name: 'עותקים (1/2)' }));
            return screen.findByRole('dialog');
        };
        const loadCopy = async (user: ReturnType<typeof renderPage>['user']) =>
            user.click(within(await openCopies(user)).getByRole('button', { name: 'טעינה ללוח: לפני' }));

        it('loads a copy as an unsaved draft, checks it, and only a save makes it real', async () => {
            vi.mocked(checkSchedule).mockResolvedValue({ violations: [MAX_SHIFTS], warnings: [] });
            const { user } = renderPage();
            await loadCopy(user);

            expect(await screen.findByText('נמצאו 1 הפרות של כללים קשיחים')).toBeInTheDocument();
            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
            const { startDate, endDate } = loadedWeek();
            expect(checkSchedule).toHaveBeenCalledWith(LOCATION, startDate, [copiedShift()]);
            expect(notify.success).toHaveBeenCalledWith('העותק "לפני" נטען ללוח', expect.stringContaining('הסידור השמור לא השתנה'));
            expect(saveAssignments).not.toHaveBeenCalled();

            await user.click(within(await openConfirm(user, 'שמירה')).getByRole('button', { name: 'שמירה' }));
            await waitFor(() => expect(saveAssignments).toHaveBeenCalledWith(LOCATION, startDate, endDate, [copiedShift()]));
        });

        it('lists the cards that could not be loaded, until dismissed', async () => {
            vi.mocked(loadScheduleCopy).mockImplementation(async () => ({
                assignments: [], skipped: [{ ...copiedShift(), employee_id: 77, reason: 'employee_gone' }],
            }));
            const { user } = renderPage();
            await loadCopy(user);

            const alert = (await screen.findByText('חלק מהמשמרות בעותק "לפני" לא נטענו')).closest('[role="alert"]') as HTMLElement;
            expect(alert).toHaveTextContent('עובד שנמחק');
            expect(alert).toHaveTextContent('העובד כבר לא פעיל באתר');
            await user.click(within(alert).getByRole('button', { name: 'סגירה' }));
            expect(screen.queryByText(/לא נטענו/)).not.toBeInTheDocument();
        });

        it('drops that list on a week change', async () => {
            vi.mocked(loadScheduleCopy).mockImplementation(async () => ({
                assignments: [], skipped: [{ ...copiedShift(), reason: 'shift_gone' }],
            }));
            const { user } = renderPage();
            await loadCopy(user);
            await screen.findByText(/לא נטענו/);

            await user.click(screen.getByRole('button', { name: 'שבוע הבא' }));

            await waitFor(() => expect(screen.queryByText(/לא נטענו/)).not.toBeInTheDocument());
        });

        it('keeps the copy on the board when its check fails', async () => {
            const error = apiError(500);
            vi.mocked(checkSchedule).mockRejectedValue(error);
            const { user } = renderPage();
            await loadCopy(user);

            await waitFor(() => expect(logError).toHaveBeenCalledWith('Schedule check of a loaded copy failed:', error));
            expect(notify.error).not.toHaveBeenCalled();
            expect(within(await openCopies(user)).getByRole('button', { name: 'חזרה לסידור השמור' })).toBeInTheDocument();
        });

        it('goes back to the saved schedule once confirmed', async () => {
            const { user } = renderPage();
            await loadCopy(user);
            await waitFor(() => expect(checkSchedule).toHaveBeenCalled());

            await user.click(within(await openCopies(user)).getByRole('button', { name: 'חזרה לסידור השמור' }));
            await user.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'חזרה לסידור' }));
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

            // The board is the saved week again
            const { startDate, endDate, assignments } = loadedWeek();
            await user.click(within(await openConfirm(user, 'שמירה')).getByRole('button', { name: 'שמירה' }));
            await waitFor(() => expect(saveAssignments).toHaveBeenCalledWith(LOCATION, startDate, endDate, assignments));
        });

        it('are never offered to, or fetched for, an employee', async () => {
            setPublished(true);
            renderPage(UserRole.EMPLOYEE);

            expect(await screen.findByTitle('שבוע הבא')).toBeInTheDocument();
            expect(screen.queryByRole('button', { name: /עותקים/ })).not.toBeInTheDocument();
            expect(getScheduleCopies).not.toHaveBeenCalled();
        });
    });

    describe('for an employee', () => {
        it('shows the published week without any editing actions', async () => {
            setPublished(true);
            renderPage(UserRole.EMPLOYEE);

            // The toolbar shows once the week has loaded; for an employee it has only the week navigation
            expect(await screen.findByTitle('שבוע הבא')).toBeInTheDocument();
            expect(screen.queryByRole('button', { name: 'שמירה' })).not.toBeInTheDocument();
            expect(screen.queryByRole('button', { name: 'פרסום' })).not.toBeInTheDocument();
            expect(screen.queryByText('הסידור לשבוע זה טרם פורסם')).not.toBeInTheDocument();
            // No shift menu: an employee can't add rows or reorder the shifts
            expect(screen.queryByRole('button', { name: 'עריכת משמרת' })).not.toBeInTheDocument();
            // No locks: only staff run the auto-assign
            expect(screen.queryByRole('button', { name: /הקפאה/ })).not.toBeInTheDocument();
        });

        it('says when the week is not published yet', async () => {
            renderPage(UserRole.EMPLOYEE);

            expect(await screen.findByText('הסידור לשבוע זה טרם פורסם')).toBeInTheDocument();
        });
    });

    describe('shift look', () => {
        it('colours a shift from its menu and saves it on the shift', async () => {
            vi.mocked(updateShiftDefinition).mockImplementation(async (_id, data) => {
                const saved = { ...MORNING, ...data };
                vi.mocked(getShiftDefinitions).mockResolvedValue([saved]);
                return saved;
            });
            const { user } = renderPage();

            const label = (await screen.findByText(MORNING.name)).closest('td')!;
            await user.click(within(label).getByRole('button', { name: 'עריכת משמרת' }));
            await user.click(await screen.findByRole('menuitem', { name: 'צבע רקע' }));
            // Clicked without moving the pointer there: in jsdom that move closes the sub menu (see ScheduleGrid.test)
            fireEvent.click(await screen.findByRole('menuitemradio', { name: 'צהוב' }));

            await waitFor(() => expect(label).toHaveStyle({ backgroundColor: '#fffbeb' }));
            expect(updateShiftDefinition).toHaveBeenCalledTimes(1);
            expect(updateShiftDefinition).toHaveBeenCalledWith(MORNING.id, { color: 'FFFBEB' });
            // The refetch brings the saved colour, so it stays
            await waitFor(() => expect(vi.mocked(getShiftDefinitions).mock.calls.length).toBeGreaterThan(1));
            expect(label).toHaveStyle({ backgroundColor: '#fffbeb' });
            expect(notify.error).not.toHaveBeenCalled();
        });
    });

    describe('page states', () => {
        it('asks for a site when none is selected', () => {
            renderPage(UserRole.SCHEDULER, { locationId: '' });

            expect(screen.getByText('בחר אתר על מנת לראות סידור')).toBeInTheDocument();
            expect(getAssignments).not.toHaveBeenCalled();
        });

        it("shows an error instead of a board that can't be saved, and reloads it", async () => {
            vi.mocked(getShiftDefinitions).mockRejectedValue(apiError(500));
            const { user } = renderPage();

            expect(await screen.findByText('טעינת הסידור נכשלה')).toBeInTheDocument();
            // Week navigation stays; editing goes
            expect(screen.getByTitle('שבוע הבא')).toBeInTheDocument();
            expect(screen.queryByRole('button', { name: 'שמירה' })).not.toBeInTheDocument();
            expect(screen.queryByRole('heading', { name: 'עובדים' })).not.toBeInTheDocument();

            vi.mocked(getShiftDefinitions).mockResolvedValue([MORNING]);
            await user.click(screen.getByRole('button', { name: 'נסה שוב' }));

            expect(await screen.findByRole('button', { name: 'שמירה' })).toBeInTheDocument();
            expect(screen.queryByText('טעינת הסידור נכשלה')).not.toBeInTheDocument();
        });
    });

    describe('check', () => {
        it('says when the board breaks no rule', async () => {
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'בדיקת סידור' }));

            await waitFor(() => expect(notify.success).toHaveBeenCalledWith('לא נמצאו הפרות', 'הסידור עומד בכל הכללים הקשיחים.'));
            const { startDate, assignments } = loadedWeek();
            expect(checkSchedule).toHaveBeenCalledWith(LOCATION, startDate, assignments);
        });

        it('lists the broken rules above the board until dismissed', async () => {
            vi.mocked(checkSchedule).mockResolvedValue({ violations: [MAX_SHIFTS], warnings: [] });
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'בדיקת סידור' }));

            const title = await screen.findByText('נמצאו 1 הפרות של כללים קשיחים');
            expect(notify.success).not.toHaveBeenCalled();
            await user.click(screen.getByRole('button', { name: 'סגירה' }));
            expect(title).not.toBeInTheDocument();
        });

        it('lists the employees under their weekly minimum apart from the violations, and counts them in the toast', async () => {
            vi.mocked(checkSchedule).mockResolvedValue({ violations: [], warnings: [MIN_SHIFTS] });
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'בדיקת סידור' }));

            await waitFor(() => expect(notify.success).toHaveBeenCalledWith(
                'לא נמצאו הפרות', 'הסידור עומד בכל הכללים הקשיחים. נמצאו 1 הערות (מפורטות מעל הלוח).',
            ));
            const alert = (await screen.findByText('עובד אחד מתחת למינימום השבועי')).closest('[role="alert"]') as HTMLElement;
            expect(alert).toHaveTextContent('1 משמרות, מתחת למינימום השבועי (3)');
            await user.click(within(alert).getByRole('button', { name: 'סגירה' }));
            expect(screen.queryByText('עובד אחד מתחת למינימום השבועי')).not.toBeInTheDocument();
        });

        it('keeps the violations when the warnings are dismissed', async () => {
            vi.mocked(checkSchedule).mockResolvedValue({ violations: [MAX_SHIFTS], warnings: [MIN_SHIFTS, { ...MIN_SHIFTS, employee_id: 10 }] });
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'בדיקת סידור' }));

            const warnings = (await screen.findByText('2 עובדים מתחת למינימום השבועי')).closest('[role="alert"]') as HTMLElement;
            await user.click(within(warnings).getByRole('button', { name: 'סגירה' }));
            expect(screen.queryByText('2 עובדים מתחת למינימום השבועי')).not.toBeInTheDocument();
            expect(screen.getByText('נמצאו 1 הפרות של כללים קשיחים')).toBeInTheDocument();
        });

        it('reports a failed check with a toast', async () => {
            const error = apiError(500);
            vi.mocked(checkSchedule).mockRejectedValue(error);
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'בדיקת סידור' }));

            await waitFor(() => expect(notify.error).toHaveBeenCalledWith(error, 'בדיקת הסידור נכשלה'));
        });
    });

    describe('publish when the check fails', () => {
        it('logs the failure and still asks to publish', async () => {
            const error = apiError(500);
            vi.mocked(checkSchedule).mockRejectedValue(error);
            const { user } = renderPage();

            const dialog = await openConfirm(user, 'פרסום');

            expect(dialog).toHaveAccessibleName('לפרסם את הסידור?');
            expect(logError).toHaveBeenCalledWith('Schedule check before publish failed:', error);
        });
    });

    describe('unpublish', () => {
        beforeEach(() => setPublished(true));

        it('returns the week to a draft once confirmed', async () => {
            const { user } = renderPage();

            const dialog = await openConfirm(user, 'ביטול פרסום');
            expect(dialog).toHaveAccessibleName('להחזיר את הסידור למצב טיוטה?');
            await user.click(within(dialog).getByRole('button', { name: 'החזרה לטיוטה' }));

            await waitFor(() => expect(setSchedulePublication).toHaveBeenCalledWith(LOCATION, loadedWeek().startDate, false));
            expect(await screen.findByText('טיוטה')).toBeInTheDocument();
        });

        it('changes nothing when cancelled', async () => {
            const { user } = renderPage();

            await user.click(within(await openConfirm(user, 'ביטול פרסום')).getByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
            expect(setSchedulePublication).not.toHaveBeenCalled();
            expect(screen.getByText('פורסם')).toBeInTheDocument();
        });
    });

    describe('auto-assign', () => {
        it('points to the weekly template when the week has no demand, until dismissed', async () => {
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'שיבוץ אוטומטי' }));

            const title = await screen.findByText('לא הוגדר תקן לשבוע זה');
            await user.click(screen.getByRole('button', { name: 'סגירה' }));
            expect(title).not.toBeInTheDocument();
        });

        it('shows what the schedule bends in red above the empty slots, and one dismiss closes both', async () => {
            vi.mocked(getWeeklyDemand).mockImplementation(async (_location, start) => [
                { shift_id: MORNING.id, position_id: GUARD.id, date: start, required_employees: 2, is_override: false },
            ]);
            vi.mocked(generateAutoSchedule).mockImplementation(async (_location, start) => ({
                status: 'OPTIMAL', failure_reason: null, penalty_score: 0, draft_assignments: [savedShift(start)],
                unfilled_slots: [{ shift_id: MORNING.id, position_id: GUARD.id, date: start, missing: 1 }],
                warnings: [{ code: 'min_shifts_lowered', employee_id: DANA.id, requested: 4, applied: 2 }],
                rule_breaks: [], long_covers: [],
            }));
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'שיבוץ אוטומטי' }));

            const breaks = (await screen.findByText('השיבוץ כולל חריגות מהכללים או מהבקשות')).closest('[role="alert"]');
            const notes = screen.getByText('השיבוץ הושלם, אבל נשארה עמדה אחת ריקה').closest('[role="alert"]');
            expect(breaks).toHaveClass('bg-red-50');
            expect(breaks).toHaveTextContent('מינימום המשמרות הורד מ-4 ל-2');
            expect(notes).toHaveClass('bg-amber-50');
            // The empty slots stay folded until the arrow is pressed
            expect(notes).not.toHaveTextContent('חסרים 1');
            const toggle = within(notes as HTMLElement).getByRole('button', { name: 'פירוט העמדות הריקות' });
            expect(toggle).toHaveAttribute('aria-expanded', 'false');
            await user.click(toggle);
            expect(toggle).toHaveAttribute('aria-expanded', 'true');
            expect(notes).toHaveTextContent('חסרים 1');
            await user.click(toggle);
            expect(notes).not.toHaveTextContent('חסרים 1');
            await user.click(toggle);
            // The red one comes first
            expect(breaks!.compareDocumentPosition(notes!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

            await user.click(within(breaks as HTMLElement).getByRole('button', { name: 'סגירה' }));
            expect(breaks).not.toBeInTheDocument();
            expect(notes).not.toBeInTheDocument();
        });

        it('keeps the frozen parts of the board on screen, until the freeze is cleared', async () => {
            vi.mocked(getWeeklyDemand).mockImplementation(async (_location, start) => [
                { shift_id: MORNING.id, position_id: GUARD.id, date: start, required_employees: 1, is_override: false },
            ]);
            vi.mocked(generateAutoSchedule).mockImplementation(async (_location, start) => ({
                status: 'OPTIMAL', failure_reason: null, penalty_score: 0, draft_assignments: [savedShift(start)],
                unfilled_slots: [], long_covers: [], warnings: [], rule_breaks: [],
            }));
            const { user } = renderPage();
            const run = async (times: number) => {
                await user.click(screen.getByRole('button', { name: 'שיבוץ אוטומטי' }));
                await waitFor(() => expect(notify.success).toHaveBeenCalledTimes(times));
            };

            await user.click(await screen.findByRole('button', { name: /^הקפאה: עובד 9$/ }));
            await user.click(screen.getByRole('button', { name: `הקפאה: ${MORNING.name} · ${GUARD.name}` }));
            expect(screen.getByText(/מוקפא: שורה אחת · עובד אחד/)).toBeInTheDocument();
            await run(1);

            const { startDate, assignments } = loadedWeek();
            expect(generateAutoSchedule).toHaveBeenLastCalledWith(LOCATION, startDate, {
                assignments, rows: [{ shift_id: MORNING.id, position_id: GUARD.id }], dates: [], employee_ids: [DANA.id], cards: [],
            }, false);

            await user.click(screen.getByRole('button', { name: 'ביטול הקפאה' }));
            expect(screen.queryByText(/מוקפא:/)).not.toBeInTheDocument();
            await run(2);
            expect(generateAutoSchedule).toHaveBeenLastCalledWith(LOCATION, startDate, undefined, false);
        });

        it('freezes a single chip, whose lock goes when the chip is removed', async () => {
            vi.mocked(getWeeklyDemand).mockImplementation(async (_location, start) => [
                { shift_id: MORNING.id, position_id: GUARD.id, date: start, required_employees: 1, is_override: false },
            ]);
            vi.mocked(generateAutoSchedule).mockImplementation(async (_location, start) => ({
                status: 'OPTIMAL', failure_reason: null, penalty_score: 0, draft_assignments: [savedShift(start)],
                unfilled_slots: [], long_covers: [], warnings: [], rule_breaks: [],
            }));
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: /^הקפאה: עובד 9 · / }));
            expect(screen.getByText(/מוקפא: שיבוץ אחד/)).toBeInTheDocument();
            await user.click(screen.getByRole('button', { name: 'שיבוץ אוטומטי' }));
            await waitFor(() => expect(notify.success).toHaveBeenCalled());

            const { startDate, assignments } = loadedWeek();
            expect(generateAutoSchedule).toHaveBeenLastCalledWith(LOCATION, startDate, {
                assignments, rows: [], dates: [], employee_ids: [],
                cards: [{ employee_id: DANA.id, shift_id: MORNING.id, date: assignments[0].date }],
            }, false);

            await user.click(screen.getByRole('button', { name: 'הסר עובד' }));
            expect(screen.queryByText(/מוקפא:/)).not.toBeInTheDocument();
        });
    });

    describe('the weights dialog', () => {
        beforeEach(() => {
            // The Radix Slider measures its thumb; jsdom has no ResizeObserver
            vi.stubGlobal('ResizeObserver', class {
                observe() {}
                unobserve() {}
                disconnect() {}
            });
        });

        afterEach(() => {
            vi.unstubAllGlobals();
        });

        /** Opens the dialog once the weights have loaded. */
        const openWeights = async (user: ReturnType<typeof renderPage>['user']) => {
            const button = await screen.findByRole('button', { name: 'כיוונון השיבוץ' });
            await waitFor(() => expect(button).toBeEnabled());
            await user.click(button);
            return screen.findByRole('dialog', { name: 'כיוונון השיבוץ' });
        };

        it("saves the location's weights", async () => {
            const { user } = renderPage();

            const dialog = await openWeights(user);
            await user.click(within(dialog).getByRole('button', { name: 'שמור' }));

            await waitFor(() => expect(notify.success).toHaveBeenCalledWith('משקלי השיבוץ נשמרו'));
            expect(updateLocationWeights).toHaveBeenCalledWith(LOCATION, WEIGHTS);
            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        });

        it('closes without saving on cancel', async () => {
            const { user } = renderPage();

            const dialog = await openWeights(user);
            await user.click(within(dialog).getByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
            expect(updateLocationWeights).not.toHaveBeenCalled();
        });
    });

    describe('the scheduling rules dialog', () => {
        const openRules = async (user: ReturnType<typeof renderPage>['user']) => {
            await user.click(await screen.findByRole('button', { name: 'כללי שיבוץ' }));
            const dialog = await screen.findByRole('dialog', { name: 'כללי שיבוץ' });
            await within(dialog).findByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)');
            return dialog;
        };

        it('saves the rules and drops the last check, which may no longer match them', async () => {
            vi.mocked(checkSchedule).mockResolvedValue({ violations: [MAX_SHIFTS], warnings: [] });
            const { user } = renderPage();
            await user.click(await screen.findByRole('button', { name: 'בדיקת סידור' }));
            const checkTitle = await screen.findByText('נמצאו 1 הפרות של כללים קשיחים');

            const dialog = await openRules(user);
            const save = within(dialog).getByRole('button', { name: 'שמירה' });
            expect(save).toBeDisabled();
            await user.selectOptions(within(dialog).getByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)'), 'week');
            await user.click(save);

            await waitFor(() => expect(notify.success).toHaveBeenCalledWith('כללי השיבוץ נשמרו'));
            expect(updateLocationRules).toHaveBeenCalledWith(LOCATION, { work_streak_scope: 'week', limit_weekend_streak: false });
            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
            expect(checkTitle).not.toBeInTheDocument();
        });

        it('keeps the dialog open with the reason when the save fails', async () => {
            vi.mocked(updateLocationRules).mockRejectedValue(apiError(500));
            const { user } = renderPage();

            const dialog = await openRules(user);
            await user.selectOptions(within(dialog).getByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)'), 'week');
            await user.click(within(dialog).getByRole('button', { name: 'שמירה' }));

            expect(await within(dialog).findByText('שמירת כללי השיבוץ נכשלה')).toBeInTheDocument();
            expect(notify.success).not.toHaveBeenCalled();
        });

        it('closes without saving on cancel', async () => {
            const { user } = renderPage();

            const dialog = await openRules(user);
            await user.selectOptions(within(dialog).getByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)'), 'week');
            await user.click(within(dialog).getByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
            expect(updateLocationRules).not.toHaveBeenCalled();
        });

        it('shows a retry when the rules fail to load', async () => {
            vi.mocked(getLocationRules).mockRejectedValue(apiError(500));
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'כללי שיבוץ' }));
            const dialog = await screen.findByRole('dialog', { name: 'כללי שיבוץ' });

            expect(await within(dialog).findByText('טעינת כללי השיבוץ נכשלה', {}, { timeout: 4000 })).toBeInTheDocument();
            vi.mocked(getLocationRules).mockResolvedValue({ id: 1, location_id: LOCATION, work_streak_scope: 'week', limit_weekend_streak: false });
            await user.click(within(dialog).getByRole('button', { name: 'נסה שוב' }));
            expect(await within(dialog).findByLabelText('רצף ימי עבודה (עד 6 ימים ברצף)')).toHaveValue('week');
        });
    });

    describe('popups from the sidebar', () => {
        it("opens the employee's settings, and closes them", async () => {
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'ערוך משמרות והעדפות עובד' }));
            const dialog = await screen.findByRole('dialog', { name: 'עובד 9' });
            await user.click(within(dialog).getByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        });

        it("opens the employee's constraints for the week, and closes them", async () => {
            const { user } = renderPage();

            await user.click(await screen.findByRole('button', { name: 'לחיצה לעריכת אילוצים: עובד 9' }));
            const dialog = await screen.findByRole('dialog', { name: 'האילוצים של עובד 9' });
            const { startDate, endDate } = loadedWeek();
            await waitFor(() => expect(getEmployeeConstraints).toHaveBeenCalledWith(DANA.id, startDate, endDate));
            await user.click(await within(dialog).findByRole('button', { name: 'ביטול' }));

            expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        });
    });

    describe('the employee list', () => {
        it("sorts the sidebar by the week's shifts", async () => {
            localStorage.clear();
            // Listed before Dana by name (the default order), with no shift this week
            const YOSSI = testEmployee(1, { location_id: LOCATION, position_ids: [GUARD.id], primary_position_id: GUARD.id });
            vi.mocked(getEmployeesByLocation).mockResolvedValue([DANA, YOSSI]);
            const { user } = renderPage();
            const sidebarOrder = async () => (await screen.findAllByRole('button', { name: /^לחיצה לעריכת אילוצים: / }))
                .map(button => button.getAttribute('aria-label'));

            expect(await sidebarOrder()).toEqual(['לחיצה לעריכת אילוצים: עובד 1', 'לחיצה לעריכת אילוצים: עובד 9']);

            await user.click(screen.getByRole('button', { name: 'מיון עובדים: לפי א-ב' }));
            await user.click(await screen.findByRole('menuitemradio', { name: 'לפי מספר משמרות' }));

            expect(await sidebarOrder()).toEqual(['לחיצה לעריכת אילוצים: עובד 9', 'לחיצה לעריכת אילוצים: עובד 1']);
        });
    });

    describe('shift order', () => {
        it("moves a shift up the board and saves the location's new order", async () => {
            const EVENING = testShift(2, { name: 'ערב', start_time: '15:00', end_time: '23:00', category: 'evening', location_id: LOCATION });
            vi.mocked(getShiftDefinitions).mockResolvedValue([MORNING, EVENING]);
            vi.mocked(updateShiftDefinition).mockImplementation(async (id, data) => testShift(id, { location_id: LOCATION, ...data }));
            const { user } = renderPage();

            const eveningLabel = (await screen.findByText('ערב')).closest('td')!;
            await user.click(within(eveningLabel).getByRole('button', { name: 'עריכת משמרת' }));
            // What the server lists after the save
            vi.mocked(getShiftDefinitions).mockResolvedValue([EVENING, { ...MORNING, sort_order: 1 }]);
            await user.click(await screen.findByRole('menuitem', { name: 'הזז למעלה' }));

            // Both start at 0 (the hours' order), so only the morning shift's number changes
            await waitFor(() => expect(updateShiftDefinition).toHaveBeenCalledWith(MORNING.id, { sort_order: 1 }));
            expect(updateShiftDefinition).toHaveBeenCalledTimes(1);
            await waitFor(() => expect(getShiftDefinitions).toHaveBeenCalledTimes(2));
            const labels = screen.getAllByRole('button', { name: 'עריכת משמרת' }).map(button => button.closest('td')!.textContent);
            expect(labels[0]).toContain('ערב');
            expect(notify.error).not.toHaveBeenCalled();
        });
    });

    describe('drag and drop', () => {
        it('refuses the same employee twice in one shift', async () => {
            // A colleague works Dana's shift too
            const AVI = testEmployee(10, { location_id: LOCATION, position_ids: [GUARD.id], primary_position_id: GUARD.id });
            vi.mocked(getEmployeesByLocation).mockResolvedValue([DANA, AVI]);
            vi.mocked(getAssignments).mockImplementation(async (_location, start, end) => (start === end ? [] : [
                savedShift(start), { ...savedShift(start), employee_id: AVI.id },
            ]));
            renderPage();

            // Dana from the sidebar, onto the colleague's chip (above the demand, since the week has none)
            const colleagueChip = await screen.findByTitle('עובד 10 מעל התקן');
            fireEvent.drop(colleagueChip.closest('td')!, {
                dataTransfer: { getData: () => JSON.stringify({ type: 'FROM_SIDEBAR', employee_id: DANA.id }) },
            });

            expect(notify.warning).toHaveBeenCalledWith('העובד כבר משובץ במשמרת זו', 'אותו עובד לא יכול להופיע פעמיים באותה משמרת.');
        });
    });

    describe('export to Yalam', () => {
        const EXPORT = 'ל-Yalam';

        it('opens the export dialog for the week on screen', async () => {
            vi.mocked(getYalamPostLinks).mockResolvedValue([
                { yalam_site_id: 4001, yalam_site_name: 'מאבטח 1 בוקר', shift_id: MORNING.id, position_id: null },
            ]);
            const { user } = renderPage();

            await chooseExport(user, EXPORT);

            expect(await screen.findByRole('dialog', { name: /ייצוא הסידור ל-Yalam/ })).toBeInTheDocument();
            const { startDate } = loadedWeek();
            await waitFor(() => expect(previewYalamExport).toHaveBeenCalledWith(LOCATION, startDate));
            expect(saveAssignments).not.toHaveBeenCalled();
        });

        it('saves unsaved edits first, once confirmed', async () => {
            const { user } = renderPage();
            await user.click(await screen.findByRole('button', { name: 'הסר עובד' }));

            await chooseExport(user, EXPORT);
            const dialog = await screen.findByRole('alertdialog');
            expect(dialog).toHaveAccessibleName('לשמור את השינויים לפני הייצוא?');
            await user.click(within(dialog).getByRole('button', { name: 'שמירה והמשך' }));

            expect(await screen.findByRole('dialog', { name: /ייצוא הסידור ל-Yalam/ })).toBeInTheDocument();
            const { startDate, endDate } = loadedWeek();
            expect(saveAssignments).toHaveBeenCalledWith(LOCATION, startDate, endDate, []);
            // The publish flow's silent save: no toast
            expect(notify.success).not.toHaveBeenCalled();
        });

        it("doesn't open when the edits aren't saved", async () => {
            vi.mocked(saveAssignments).mockRejectedValue(apiError(500));
            const { user } = renderPage();
            await user.click(await screen.findByRole('button', { name: 'הסר עובד' }));

            await chooseExport(user, EXPORT);
            const dialog = await screen.findByRole('alertdialog');
            await user.click(within(dialog).getByRole('button', { name: 'שמירה והמשך' }));

            await waitFor(() => expect(notify.error).toHaveBeenCalledWith(expect.anything(), 'שמירת הסידור נכשלה'));
            expect(screen.queryByRole('dialog', { name: /ייצוא הסידור ל-Yalam/ })).not.toBeInTheDocument();
        });

        it('needs the Yalam unit of the location', async () => {
            const { user } = renderPage(UserRole.SCHEDULER, { locations: [testLocation(LOCATION)] });

            await user.click(await screen.findByRole('button', { name: 'ייצוא' }));

            const item = await screen.findByRole('menuitem', { name: /ל-Yalam/ });
            expect(item).toHaveAttribute('aria-disabled', 'true');
            expect(item).toHaveTextContent('יש לבחור קודם את היחידה של האתר ב-Yalam');
        });

        it('is not offered in the demo', async () => {
            vi.mocked(getDemoStatus).mockResolvedValue({ enabled: true, sandbox_ttl_hours: 24 });
            renderPage();

            await screen.findByRole('button', { name: 'שמירה' });
            await waitFor(() => expect(screen.queryByRole('button', { name: 'ייצוא' })).not.toBeInTheDocument());
        });
    });

    describe('export to Mishmarot', () => {
        const EXPORT = 'ל-Mishmarot';

        it('opens the export dialog, without a Yalam unit', async () => {
            const { user } = renderPage(UserRole.SCHEDULER, { locations: [testLocation(LOCATION)] });
            await chooseExport(user, EXPORT);
            expect(await screen.findByRole('dialog', { name: /ייצוא הסידור ל-Mishmarot/ })).toBeInTheDocument();
            expect(saveAssignments).not.toHaveBeenCalled();
        });

        it('saves unsaved edits first, once confirmed', async () => {
            const { user } = renderPage();
            await user.click(await screen.findByRole('button', { name: 'הסר עובד' }));
            await chooseExport(user, EXPORT);
            const dialog = await screen.findByRole('alertdialog');
            expect(dialog).toHaveTextContent('ל-Mishmarot נשלח הסידור השמור');
            await user.click(within(dialog).getByRole('button', { name: 'שמירה והמשך' }));
            expect(await screen.findByRole('dialog', { name: /ייצוא הסידור ל-Mishmarot/ })).toBeInTheDocument();
            expect(saveAssignments).toHaveBeenCalledTimes(1);
        });
    });
});
