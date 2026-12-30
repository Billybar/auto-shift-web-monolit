import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { verifyYalamCode } from '@/api/externalAccounts';
import { apiError } from '@/test/apiErrors';
import { renderWithProviders } from '@/test/renderWithProviders';
import type { ExternalAccount, ExternalSignIn } from '@/types';
import YalamCodeForm from './YalamCodeForm';

vi.mock('@/api/externalAccounts');

const ACCOUNT: ExternalAccount = { source: 'yalam', username: 'sched1', last_synced_at: null };
const SENT: ExternalSignIn = { account: null, code_sent_to: '***-***4567' };

const renderForm = (initialSentTo?: string | null) => {
    const sendCode = vi.fn<() => Promise<ExternalSignIn>>().mockResolvedValue(SENT);
    const onSignedIn = vi.fn();
    const onCancel = vi.fn();
    const rendered = renderWithProviders(
        <YalamCodeForm initialSentTo={initialSentTo} sendCode={sendCode} onSignedIn={onSignedIn} onCancel={onCancel} />,
    );
    return { ...rendered, sendCode, onSignedIn, onCancel };
};

const codeInput = () => screen.findByLabelText('הקוד מה-SMS');
const verifyButton = () => screen.getByRole('button', { name: 'אימות' });

describe('YalamCodeForm', () => {
    beforeEach(() => {
        vi.mocked(verifyYalamCode).mockResolvedValue(ACCOUNT);
    });

    it('sends a text only when asked, then signs in with the code', async () => {
        const { user, sendCode, onSignedIn } = renderForm();
        expect(sendCode).not.toHaveBeenCalled();
        expect(screen.queryByLabelText('הקוד מה-SMS')).not.toBeInTheDocument();

        await user.click(screen.getByRole('button', { name: 'שלח קוד ב-SMS' }));

        const input = await codeInput();
        expect(screen.getByText('***-***4567')).toBeInTheDocument();
        expect(input).toHaveAttribute('autocomplete', 'one-time-code');
        await user.type(input, '482913');
        await user.click(verifyButton());

        await waitFor(() => expect(onSignedIn).toHaveBeenCalled());
        expect(onSignedIn.mock.calls[0][0]).toEqual(ACCOUNT);
        expect(verifyYalamCode).toHaveBeenCalledExactlyOnceWith('482913');
        expect(sendCode).toHaveBeenCalledOnce();
    });

    it('starts at the code when one was already sent, and needs all 6 digits', async () => {
        const { user } = renderForm('');
        const input = await codeInput();

        await user.type(input, '4829');
        expect(verifyButton()).toBeDisabled();

        await user.clear(input);
        await user.paste(' 482 913 x7');
        expect(input).toHaveValue('482913');
        expect(verifyButton()).toBeEnabled();
    });

    it('is done at once when Yalam wants no code', async () => {
        const { user, sendCode, onSignedIn } = renderForm();
        sendCode.mockResolvedValue({ account: ACCOUNT, code_sent_to: null });

        await user.click(screen.getByRole('button', { name: 'שלח קוד ב-SMS' }));

        await waitFor(() => expect(onSignedIn).toHaveBeenCalledWith(ACCOUNT));
        expect(screen.queryByLabelText('הקוד מה-SMS')).not.toBeInTheDocument();
    });

    it('explains a code that failed to be sent', async () => {
        const { user, sendCode } = renderForm();
        sendCode.mockRejectedValue(apiError(429, 'external_rate_limited'));

        await user.click(screen.getByRole('button', { name: 'שלח קוד ב-SMS' }));

        expect(await screen.findByText(/בוצעו יותר מדי התחברויות ל-Yalam/)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'שלח קוד ב-SMS' })).toBeEnabled();
    });

    it('keeps the form after a wrong code, so it can be corrected', async () => {
        vi.mocked(verifyYalamCode).mockRejectedValueOnce(apiError(400, 'external_code_invalid'));
        const { user, onSignedIn } = renderForm('');
        const input = await codeInput();

        await user.type(input, '000000{Enter}');
        expect(await screen.findByText(/הקוד שגוי/)).toBeInTheDocument();
        // A new text isn't needed for that
        expect(screen.getByRole('button', { name: /שלח קוד חדש/ })).toBeDisabled();

        await user.clear(input);
        await user.type(input, '482913{Enter}');
        await waitFor(() => expect(onSignedIn).toHaveBeenCalled());
    });

    it('offers a new code right away once the code expired', async () => {
        vi.mocked(verifyYalamCode).mockRejectedValueOnce(apiError(409, 'external_code_expired'));
        const { user, sendCode } = renderForm('');

        await user.type(await codeInput(), '482913{Enter}');
        expect(await screen.findByText(/הקוד כבר לא בתוקף/)).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'שלח קוד חדש' }));

        await waitFor(() => expect(sendCode).toHaveBeenCalledOnce());
        expect(await codeInput()).toHaveValue('');
        expect(screen.queryByText(/הקוד כבר לא בתוקף/)).not.toBeInTheDocument();
    });

    it('cancels', async () => {
        const { user, onCancel } = renderForm();

        await user.click(screen.getByRole('button', { name: 'ביטול' }));

        expect(onCancel).toHaveBeenCalledOnce();
    });

    describe('the wait for another text', () => {
        beforeEach(() => {
            vi.useFakeTimers();
        });
        afterEach(() => {
            vi.useRealTimers();
        });

        it('is a minute', async () => {
            const { sendCode } = renderForm('');
            expect(screen.getByRole('button', { name: 'שלח קוד חדש (בעוד 60 שניות)' })).toBeDisabled();

            for (let second = 0; second < 60; second++) {
                await act(() => vi.advanceTimersByTimeAsync(1000));
            }
            fireEvent.click(screen.getByRole('button', { name: 'שלח קוד חדש' }));
            await act(() => vi.advanceTimersByTimeAsync(0));

            expect(sendCode).toHaveBeenCalledOnce();
            expect(screen.getByRole('button', { name: 'שלח קוד חדש (בעוד 60 שניות)' })).toBeDisabled();
        });
    });
});
