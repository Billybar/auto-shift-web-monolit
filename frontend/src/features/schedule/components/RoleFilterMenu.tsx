// src/features/schedule/components/RoleFilterMenu.tsx
import type { ReactNode } from 'react';
import { DropdownMenu } from 'radix-ui';
import { Check, ChevronDown } from 'lucide-react';

import Button from '@/components/ui/Button';
import type { Position } from '@/types';
import { MENU_CLASS, MENU_ITEM_CLASS } from './menuClasses';

// A role's id, or the employees who hold no active role
export type RoleKey = number | 'none';

const NO_ROLE_LABEL = 'ללא תפקיד';

function RoleCheckbox({ checked, onToggle, children }: { checked: boolean, onToggle: () => void, children: ReactNode }) {
    return (
        <DropdownMenu.CheckboxItem
            checked={checked}
            onCheckedChange={onToggle}
            // Stays open, so several roles can be ticked in a row
            onSelect={e => e.preventDefault()}
            className={MENU_ITEM_CLASS}
        >
            <span className="w-3.5 shrink-0">
                <DropdownMenu.ItemIndicator><Check size={14} /></DropdownMenu.ItemIndicator>
            </span>
            {children}
        </DropdownMenu.CheckboxItem>
    );
}

// The sidebar's role filter: a field that opens a checkbox per role; nothing ticked shows everyone
export default function RoleFilterMenu({ positions, selected, onChange }: {
    // The location's active roles
    positions: Position[],
    selected: ReadonlySet<RoleKey>,
    onChange: (next: ReadonlySet<RoleKey>) => void,
}) {
    const toggle = (key: RoleKey) => {
        const next = new Set(selected);
        if (next.has(key)) next.delete(key);
        else next.add(key);
        onChange(next);
    };

    const tickedNames = [
        ...positions.filter(p => selected.has(p.id)).map(p => p.name),
        ...(selected.has('none') ? [NO_ROLE_LABEL] : []),
    ];
    const summary = tickedNames.length > 0 ? tickedNames.join(', ') : 'כל התפקידים';

    return (
        <DropdownMenu.Root dir="rtl" modal={false}>
            <DropdownMenu.Trigger asChild>
                <Button
                    variant="field"
                    size="sm"
                    aria-label={`סינון לפי תפקיד: ${summary}`}
                    title={summary}
                    className="w-full justify-between px-2 font-normal"
                >
                    <span className="truncate">{summary}</span>
                    <ChevronDown size={14} className="shrink-0 text-slate-400" />
                </Button>
            </DropdownMenu.Trigger>

            <DropdownMenu.Portal>
                <DropdownMenu.Content align="start" sideOffset={4} collisionPadding={8} className={MENU_CLASS}>
                    {positions.map(p => (
                        <RoleCheckbox key={p.id} checked={selected.has(p.id)} onToggle={() => toggle(p.id)}>
                            {p.name}
                        </RoleCheckbox>
                    ))}
                    <RoleCheckbox checked={selected.has('none')} onToggle={() => toggle('none')}>
                        {NO_ROLE_LABEL}
                    </RoleCheckbox>
                    <DropdownMenu.Separator className="my-1 h-px bg-slate-200" />
                    <DropdownMenu.Item
                        onSelect={() => onChange(new Set())}
                        disabled={tickedNames.length === 0}
                        className={MENU_ITEM_CLASS}
                    >
                        <span className="w-3.5 shrink-0" />
                        הצג הכל
                    </DropdownMenu.Item>
                </DropdownMenu.Content>
            </DropdownMenu.Portal>
        </DropdownMenu.Root>
    );
}
