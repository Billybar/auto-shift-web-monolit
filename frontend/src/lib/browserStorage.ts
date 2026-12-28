// localStorage that never throws: it can be blocked or full, and then a choice is only asked again next time

export const readStored = (key: string): string | null => {
    try {
        return localStorage.getItem(key);
    } catch {
        return null;
    }
};

export const store = (key: string, value: string): void => {
    try {
        localStorage.setItem(key, value);
    } catch {
        // Not remembered
    }
};
