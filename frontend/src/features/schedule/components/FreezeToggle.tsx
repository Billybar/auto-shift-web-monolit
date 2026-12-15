// src/features/schedule/components/FreezeToggle.tsx
import { Lock, LockOpen } from 'lucide-react';

import IconButton from '@/components/ui/IconButton';

interface FreezeToggleProps {
    // What it freezes, by name: a row, a day, an employee or one card
    target: string;
    isFrozen: boolean;
    onToggle: () => void;
    className?: string;
}

/** The lock that keeps a part of the board as it is in the next auto-assign. */
export default function FreezeToggle({ target, isFrozen, onToggle, className }: FreezeToggleProps) {
    const Icon = isFrozen ? Lock : LockOpen;
    return (
        <IconButton
            label={isFrozen ? `ביטול הקפאה: ${target}` : `הקפאה: ${target}`}
            aria-pressed={isFrozen}
            tone={isFrozen ? 'primary' : 'neutral'}
            size="sm"
            onClick={onToggle}
            className={className}
        >
            <Icon size={14} />
        </IconButton>
    );
}
