// frontend/src/hooks/useStoredChoice.ts
import { useCallback, useState } from 'react';

const readChoice = <T extends string>(key: string, initial: T, allowed: readonly T[]): T => {
    try {
        const stored = localStorage.getItem(key);
        // A value from an older version (or edited by hand) falls back to the default
        return stored !== null && (allowed as readonly string[]).includes(stored) ? (stored as T) : initial;
    } catch {
        // Storage blocked (privacy mode): fall back to the default
        return initial;
    }
};

/**
 * One of a few string options, remembered in this browser (localStorage).
 * When storage is unavailable it still works, it just isn't remembered.
 */
export function useStoredChoice<T extends string>(key: string, initial: T, allowed: readonly T[]): [T, (next: T) => void] {
    const [value, setValue] = useState(() => readChoice(key, initial, allowed));

    const set = useCallback((next: T) => {
        setValue(next);
        try {
            localStorage.setItem(key, next);
        } catch {
            // Not remembered; the choice still applies for this visit
        }
    }, [key]);

    return [value, set];
}
