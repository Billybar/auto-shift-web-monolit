// frontend/src/hooks/useYalamCode.ts
import { useEffect, useState } from 'react';
import { useMutation } from '@tanstack/react-query';

import { logError, toAppError } from '@/api/errors';
import { verifyYalamCode } from '@/api/externalAccounts';
import type { ExternalAccount, ExternalSignIn } from '@/types';

// How long to wait before asking for another SMS, which may just be late
const RESEND_WAIT_SECONDS = 60;
const CODE_LENGTH = 6;

/** Whether a Yalam call failed only because Yalam wants a new sign-in with an SMS code. */
export const isYalamCodeRequired = (error: unknown): boolean =>
    !!error && toAppError(error).code === 'external_code_required';

export interface YalamCodeOptions {
    // The masked phone a code already went to ('' when Yalam didn't say which), or null when none was sent yet
    initialSentTo?: string | null;
    // Starts the sign-in, which texts a code; answers with the account when Yalam wanted no code
    sendCode: () => Promise<ExternalSignIn>;
    onSignedIn: (account: ExternalAccount) => void;
}

/** The second step of a Yalam sign-in: have Yalam text a code, then check the one the user typed. */
export function useYalamCode({ initialSentTo = null, sendCode, onSignedIn }: YalamCodeOptions) {
    const [sentTo, setSentTo] = useState<string | null>(initialSentTo);
    const [code, setCodeText] = useState('');
    const [resendIn, setResendIn] = useState(initialSentTo === null ? 0 : RESEND_WAIT_SECONDS);

    useEffect(() => {
        if (resendIn <= 0) return;
        const timer = window.setTimeout(() => setResendIn(resendIn - 1), 1000);
        return () => window.clearTimeout(timer);
    }, [resendIn]);

    const sendMutation = useMutation({
        mutationFn: sendCode,
        onSuccess: ({ account, code_sent_to }) => {
            if (account) {
                onSignedIn(account);
                return;
            }
            setSentTo(code_sent_to ?? '');
            setCodeText('');
            setResendIn(RESEND_WAIT_SECONDS);
        },
        onError: (error) => logError('Failed to send a Yalam code:', error),
    });

    const verifyMutation = useMutation({
        mutationFn: () => verifyYalamCode(code),
        onSuccess: onSignedIn,
        onError: (error) => {
            logError('Failed to verify the Yalam code:', error);
            // Only a new code helps now, so don't make the user wait for it
            if (toAppError(error).code === 'external_code_expired') setResendIn(0);
        },
    });

    const failure = sendMutation.error ?? verifyMutation.error;

    return {
        sentTo,
        code,
        // Keeps the digits only, so a code pasted with spaces works
        setCode: (text: string) => setCodeText(text.replace(/[^0-9]/g, '').slice(0, CODE_LENGTH)),
        isComplete: code.length === CODE_LENGTH,
        send: () => {
            verifyMutation.reset();
            sendMutation.mutate();
        },
        isSending: sendMutation.isPending,
        resendIn,
        verify: () => {
            sendMutation.reset();
            verifyMutation.mutate();
        },
        isVerifying: verifyMutation.isPending,
        error: failure ? toAppError(failure).message : null,
    };
}
