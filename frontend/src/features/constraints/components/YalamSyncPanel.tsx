// src/features/constraints/components/YalamSyncPanel.tsx
import type { FormEvent } from 'react';
import { KeyRound, Loader2, RefreshCw } from 'lucide-react';
import InlineAlert from '@/components/ui/InlineAlert';
import Button from '@/components/ui/Button';
import FormField from '@/components/ui/FormField';
import { Input, Select } from '@/components/ui/Input';
import YalamCodeForm from '@/components/yalam/YalamCodeForm';
import type { YalamSync } from '@/features/constraints/hooks/useYalamSync';
import { unitKey, unitLabel } from '@/lib/yalamUnits';

export interface YalamSyncPanelProps {
    sync: YalamSync;
    onClose: () => void;
}

const formatSyncedAt = (iso: string) =>
    new Date(iso).toLocaleString('he-IL', { day: 'numeric', month: 'numeric', hour: '2-digit', minute: '2-digit' });

/** The "sync from Yalam" tab of the import modal: connect the login once, then sync a week in one click. */
export default function YalamSyncPanel({ sync, onClose }: YalamSyncPanelProps) {
    const busy = sync.isConnecting || sync.isSyncing;

    if (sync.isLoadingAccount) {
        return (
            <div className="p-10 flex justify-center text-slate-400" role="status" aria-label="טוען">
                <Loader2 className="animate-spin" size={24} />
            </div>
        );
    }

    if (sync.accountLoadError) {
        return (
            <div className="p-6">
                <InlineAlert
                    variant="error"
                    title="טעינת פרטי החיבור ל-Yalam נכשלה"
                    action={{ label: 'נסה שוב', onClick: sync.reloadAccount }}
                >
                    {sync.accountLoadError}
                </InlineAlert>
            </div>
        );
    }

    if (sync.showLoginForm && sync.codeStep) {
        return (
            <div className="p-6">
                <YalamCodeForm key="connect" {...sync.codeStep} onCancel={sync.cancelConnectCode} />
            </div>
        );
    }

    if (sync.showLoginForm) {
        const handleConnect = async (e: FormEvent) => {
            e.preventDefault();
            await sync.connect();
        };

        return (
            <form onSubmit={handleConnect} className="p-6 space-y-5">
                {sync.error && <InlineAlert variant="error" title="החיבור נכשל">{sync.error}</InlineAlert>}

                <p className="text-sm text-slate-600">
                    התחבר עם שם המשתמש והסיסמה שלך ב-Yalam, ומאז האילוצים יגיעו בלחיצה אחת, בלי לשמור ולהעלות קבצים.
                    Yalam תשלח לך קוד ב-SMS, ומדי פעם תבקש קוד חדש.
                </p>

                <FormField label="שם משתמש ב-Yalam" htmlFor="yalam-username">
                    <Input
                        id="yalam-username"
                        autoComplete="off"
                        value={sync.username}
                        onChange={(e) => sync.setUsername(e.target.value)}
                        disabled={busy}
                        className="rounded-lg p-2.5"
                    />
                </FormField>

                <FormField
                    label="סיסמה ב-Yalam"
                    htmlFor="yalam-password"
                    hint="הסיסמה נשמרת מוצפנת, ומשמשת רק למשיכת האילוצים."
                >
                    <Input
                        id="yalam-password"
                        type="password"
                        autoComplete="new-password"
                        value={sync.password}
                        onChange={(e) => sync.setPassword(e.target.value)}
                        disabled={busy}
                        className="rounded-lg p-2.5"
                    />
                </FormField>

                <div className="flex justify-end gap-3 pt-4 border-t border-slate-100 mt-2">
                    <Button
                        variant="secondary"
                        onClick={sync.isReplacingAccount ? sync.cancelReplacingAccount : onClose}
                        disabled={busy}
                        className="px-5 py-2.5"
                    >
                        ביטול
                    </Button>
                    <Button type="submit" loading={sync.isConnecting} className="px-5 py-2.5 shadow-sm">
                        {sync.isConnecting ? 'מתחבר ל-Yalam...' : (
                            <>
                                <KeyRound size={18} />
                                חבר חשבון
                            </>
                        )}
                    </Button>
                </div>
            </form>
        );
    }

    const savedLogin = (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm">
            <span className="text-slate-700">
                מחובר ל-Yalam כ-<span className="font-semibold" dir="ltr">{sync.account?.username}</span>
                {sync.account?.last_synced_at && (
                    <span className="text-slate-500"> · סונכרן לאחרונה {formatSyncedAt(sync.account.last_synced_at)}</span>
                )}
            </span>
            <span className="flex gap-3">
                <Button variant="link" size="sm" onClick={sync.startReplacingAccount} disabled={busy}>
                    החלף חשבון
                </Button>
                <Button variant="link" size="sm" onClick={() => void sync.disconnect()} disabled={busy}>
                    נתק
                </Button>
            </span>
        </div>
    );
    const disconnectAlert = sync.disconnectError && (
        <InlineAlert variant="error" title="ניתוק החשבון נכשל">{sync.disconnectError}</InlineAlert>
    );

    if (sync.codeStep) {
        return (
            <div className="p-6 space-y-5">
                {disconnectAlert}
                {savedLogin}
                <YalamCodeForm key="again" {...sync.codeStep} onCancel={onClose} />
            </div>
        );
    }

    const handleSync = async (e: FormEvent) => {
        e.preventDefault();
        // A clean sync closes the modal; anything the user should act on stays on screen
        if (await sync.sync()) onClose();
    };

    return (
        <form onSubmit={handleSync} className="p-6 space-y-5">
            {sync.error && <InlineAlert variant="error" title="הסנכרון נכשל">{sync.error}</InlineAlert>}
            {disconnectAlert}
            {savedLogin}

            {/* The unit */}
            {sync.unitsLoadError ? (
                <InlineAlert
                    variant="error"
                    title="טעינת היחידות מ-Yalam נכשלה"
                    action={{ label: 'נסה שוב', onClick: sync.reloadUnits }}
                >
                    {sync.unitsLoadError}
                </InlineAlert>
            ) : (
                <FormField
                    label="יחידה ב-Yalam"
                    htmlFor="yalam-unit"
                    hint="היחידה נשמרת לאתר, ובפעם הבאה תיבחר מעצמה."
                >
                    <Select
                        id="yalam-unit"
                        value={sync.selectedUnitKey}
                        onChange={(e) => sync.setUnitKey(e.target.value)}
                        disabled={busy || sync.isLoadingUnits}
                        className="rounded-lg p-2.5"
                    >
                        <option value="" disabled>{sync.isLoadingUnits ? 'טוען יחידות...' : 'בחר יחידה'}</option>
                        {sync.units.map(unit => (
                            <option key={unitKey(unit)} value={unitKey(unit)}>{unitLabel(unit, sync.units)}</option>
                        ))}
                    </Select>
                </FormField>
            )}

            {/* The week */}
            <FormField label="תאריך תחילת שבוע (ראשון)" htmlFor="yalam-week-start">
                <Input
                    id="yalam-week-start"
                    type="date"
                    value={sync.weekStart}
                    onChange={(e) => sync.setWeekStart(e.target.value)}
                    disabled={busy}
                    className="rounded-lg p-2.5"
                />
            </FormField>

            <div className="flex justify-end gap-3 pt-4 border-t border-slate-100 mt-2">
                <Button variant="secondary" onClick={onClose} disabled={busy} className="px-5 py-2.5">
                    ביטול
                </Button>
                <Button
                    type="submit"
                    loading={sync.isSyncing}
                    disabled={!sync.selectedUnitKey}
                    className="px-5 py-2.5 shadow-sm"
                >
                    {sync.isSyncing ? 'מסנכרן מ-Yalam...' : (
                        <>
                            <RefreshCw size={18} />
                            סנכרן עכשיו
                        </>
                    )}
                </Button>
            </div>
        </form>
    );
}
