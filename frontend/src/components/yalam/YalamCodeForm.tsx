// src/components/yalam/YalamCodeForm.tsx
import type { FormEvent } from 'react';
import { MessageSquare, ShieldCheck } from 'lucide-react';

import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import InlineAlert from '@/components/ui/InlineAlert';
import { Input } from '@/components/ui/Input';
import { useYalamCode, type YalamCodeOptions } from '@/hooks/useYalamCode';

interface YalamCodeFormProps extends YalamCodeOptions {
    onCancel: () => void;
}

/**
 * The SMS code of a Yalam sign-in, shared by the constraints sync and the schedule export. A text is sent
 * only when the user asks for it, unless the caller already had one sent (`initialSentTo`). Mount it once
 * per sign-in: it starts empty.
 */
export default function YalamCodeForm({ onCancel, ...options }: YalamCodeFormProps) {
    const signIn = useYalamCode(options);
    const isSent = signIn.sentTo !== null;
    const busy = signIn.isSending || signIn.isVerifying;

    const handleSubmit = (e: FormEvent) => {
        e.preventDefault();
        if (isSent) signIn.verify();
        else signIn.send();
    };

    return (
        <form onSubmit={handleSubmit} className="space-y-5" aria-label="קוד אימות של Yalam">
            <div className="space-y-1">
                <h3 className="font-semibold text-slate-800">נדרש קוד אימות</h3>
                <p className="text-sm text-slate-600">
                    {!isSent ? (
                        'Yalam דורשת התחברות מחדש עם קוד. הקוד יישלח ב-SMS לטלפון שרשום בחשבון שלך ב-Yalam.'
                    ) : (
                        <>
                            Yalam שלחה קוד ב-SMS לטלפון
                            {signIn.sentTo ? <> <span dir="ltr" className="font-semibold">{signIn.sentTo}</span></> : ' שרשום בחשבון'}
                            . הקוד תקף ל-5 דקות.
                        </>
                    )}
                </p>
            </div>

            {signIn.error && <InlineAlert variant="error" title="האימות נכשל">{signIn.error}</InlineAlert>}

            {isSent && (
                <div className="space-y-2">
                    <FormField label="הקוד מה-SMS" htmlFor="yalam-code">
                        <Input
                            id="yalam-code"
                            dir="ltr"
                            inputMode="numeric"
                            autoComplete="one-time-code"
                            autoFocus
                            value={signIn.code}
                            onChange={(e) => signIn.setCode(e.target.value)}
                            disabled={busy}
                            className="rounded-lg p-2.5"
                        />
                    </FormField>
                    <Button variant="link" size="sm" onClick={signIn.send} disabled={busy || signIn.resendIn > 0}>
                        {signIn.resendIn > 0 ? `שלח קוד חדש (בעוד ${signIn.resendIn} שניות)` : 'שלח קוד חדש'}
                    </Button>
                </div>
            )}

            <div className="flex justify-end gap-3 pt-4 border-t border-slate-100">
                <Button variant="secondary" onClick={onCancel} disabled={busy} className="px-5 py-2.5">
                    ביטול
                </Button>
                {isSent ? (
                    <Button
                        type="submit"
                        loading={signIn.isVerifying}
                        disabled={!signIn.isComplete || signIn.isSending}
                        className="px-5 py-2.5 shadow-sm"
                    >
                        {signIn.isVerifying ? 'מאמת...' : <><ShieldCheck size={18} />אימות</>}
                    </Button>
                ) : (
                    <Button type="submit" loading={signIn.isSending} className="px-5 py-2.5 shadow-sm">
                        {signIn.isSending ? 'שולח...' : <><MessageSquare size={18} />שלח קוד ב-SMS</>}
                    </Button>
                )}
            </div>
        </form>
    );
}
