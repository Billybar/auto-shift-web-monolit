import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useStoredChoice } from './useStoredChoice';

const KEY = 'test.choice';
const OPTIONS = ['a', 'b', 'c'] as const;

describe('useStoredChoice', () => {
    beforeEach(() => {
        localStorage.clear();
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it('starts from the default when nothing is stored', () => {
        const { result } = renderHook(() => useStoredChoice(KEY, 'a', OPTIONS));

        expect(result.current[0]).toBe('a');
    });

    it('starts from the stored value', () => {
        localStorage.setItem(KEY, 'c');

        const { result } = renderHook(() => useStoredChoice(KEY, 'a', OPTIONS));

        expect(result.current[0]).toBe('c');
    });

    it('ignores a stored value that is not an option', () => {
        localStorage.setItem(KEY, 'gone');

        const { result } = renderHook(() => useStoredChoice(KEY, 'a', OPTIONS));

        expect(result.current[0]).toBe('a');
    });

    it('updates and remembers the value', () => {
        const { result } = renderHook(() => useStoredChoice(KEY, 'a', OPTIONS));

        act(() => result.current[1]('b'));

        expect(result.current[0]).toBe('b');
        expect(localStorage.getItem(KEY)).toBe('b');
    });

    it('still works when storage is blocked', () => {
        vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked'); });
        vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked'); });

        const { result } = renderHook(() => useStoredChoice(KEY, 'a', OPTIONS));
        expect(result.current[0]).toBe('a');

        act(() => result.current[1]('b'));
        expect(result.current[0]).toBe('b');
    });
});
