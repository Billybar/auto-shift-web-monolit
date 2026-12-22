// src/lib/yalamUnits.ts
// The Yalam unit of a location: one per location, picked in the constraints sync or the schedule export
// (a location that spans several units switches between them), and the picker's helpers.
import type { LocationData, YalamUnit, YalamUnitOption } from '@/types';

/** A unit's ids as one string, for a <select> value. */
export const unitKey = (unit: YalamUnit): string => `${unit.customer_id}:${unit.branch_id}:${unit.comp_id}`;

/** How a unit reads in the picker: the company, after its customer and branch when the login sees several. */
export const unitLabel = (unit: YalamUnitOption, units: YalamUnitOption[]): string => {
    const severalParents = new Set(units.map(u => `${u.customer_id}:${u.branch_id}`)).size > 1;
    return severalParents ? `${unit.customer_name} / ${unit.branch_name} / ${unit.comp_name}` : unit.comp_name;
};

/** The unit saved on the location, or null while none was picked. */
export const savedUnitOf = (location?: LocationData): YalamUnit | null =>
    location?.yalam_customer_id && location.yalam_branch_id && location.yalam_comp_id
        ? { customer_id: location.yalam_customer_id, branch_id: location.yalam_branch_id, comp_id: location.yalam_comp_id }
        : null;

/** The picker's value: the user's pick, else the saved unit when the login sees it, else the only unit. */
export const selectedUnitKeyOf = (chosen: string, savedKey: string, units: YalamUnitOption[]): string => {
    if (chosen) return chosen;
    if (savedKey && units.some(u => unitKey(u) === savedKey)) return savedKey;
    return units.length === 1 ? unitKey(units[0]) : '';
};
