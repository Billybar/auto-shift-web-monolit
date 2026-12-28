// src/components/mishmarot/MishmarotExtensionGate.tsx
import type { ReactNode } from 'react';

import InlineAlert from '@/components/ui/InlineAlert';
import Spinner from '@/components/ui/Spinner';
import type { MishmarotDepartments } from '@/hooks/useMishmarotDepartments';
import { MISHMAROT_EXTENSION_URL } from '@/lib/mishmarotExtension';

export interface MishmarotExtensionGateProps {
    mishmarot: MishmarotDepartments;
    // The title in a browser that can't have the extension, and what to do there instead
    unsupportedTitle: string;
    unsupportedHint?: string;
    children: ReactNode;
}

/** Shows its children once the browser extension answers; until then, how to get it. */
export default function MishmarotExtensionGate({
    mishmarot, unsupportedTitle, unsupportedHint, children,
}: MishmarotExtensionGateProps) {
    if (!mishmarot.isSupported) {
        return <InlineAlert variant="info" title={unsupportedTitle}>{unsupportedHint}</InlineAlert>;
    }

    if (mishmarot.isChecking) return <div className="py-6 flex justify-center"><Spinner size="sm" /></div>;

    if (!mishmarot.isInstalled) {
        return (
            <InlineAlert
                variant="info"
                title="נדרש התוסף של AutoShift לדפדפן"
                action={{ label: 'בדוק שוב', onClick: mishmarot.checkAgain }}
            >
                <p>
                    התוסף עובד מתוך ה-Mishmarot שאתה כבר מחובר אליו, בלי סיסמה ובלי לשמור קבצים.
                    אחרי ההתקנה, רענן את הדף.
                </p>
                {MISHMAROT_EXTENSION_URL && (
                    <a href={MISHMAROT_EXTENSION_URL} target="_blank" rel="noreferrer" className="font-semibold underline">
                        להתקנת התוסף
                    </a>
                )}
            </InlineAlert>
        );
    }

    return children;
}
