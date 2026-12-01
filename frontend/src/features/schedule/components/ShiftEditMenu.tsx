// src/features/schedule/components/ShiftEditMenu.tsx
import type { ReactNode } from 'react';
import { DropdownMenu } from 'radix-ui';
import { ArrowDown, ArrowUp, Check, ChevronLeft, Minus, Palette, Plus, Pencil, SeparatorHorizontal } from 'lucide-react';

import IconButton from '@/components/ui/IconButton';
import { toCssColor } from '@/lib/color';
import { SHIFT_COLORS, SHIFT_DIVIDERS } from '@/features/schedule/hooks/shiftAppearance';
import type { ShiftDivider } from '@/types';

const ITEM_CLASS = "w-full flex items-center gap-2 px-3 py-1.5 text-sm text-slate-700 outline-none cursor-pointer data-[highlighted]:bg-slate-100 data-[state=open]:bg-slate-100 data-[disabled]:opacity-50 data-[disabled]:cursor-default transition-colors whitespace-nowrap";
const CONTENT_CLASS = "z-50 min-w-36 bg-white border border-slate-200 rounded-lg shadow-lg py-1";
const SEPARATOR = <DropdownMenu.Separator className="my-1 h-px bg-slate-200" />;

// The preview bar of each line choice; auto has none, it depends on the next shift
const DIVIDER_PREVIEW: Record<ShiftDivider, string> = {
    auto: '',
    none: 'h-0.5 bg-slate-300',
    medium: 'h-[3px] bg-slate-400',
    thick: 'h-[6px] bg-slate-400',
};

// "No colour" is the empty value: a radio group's values are strings
const NO_COLOR = '';

/** A sub menu of radio choices, each with the check of the current one. */
function RadioSubMenu({ icon, label, value, onValueChange, disabled, children }: {
    icon: ReactNode,
    label: string,
    value: string,
    onValueChange: (value: string) => void,
    disabled: boolean,
    children: ReactNode,
}) {
    return (
        <DropdownMenu.Sub>
            <DropdownMenu.SubTrigger disabled={disabled} className={ITEM_CLASS}>
                {icon} {label}
                <ChevronLeft size={14} className="ms-auto text-slate-400" />
            </DropdownMenu.SubTrigger>
            <DropdownMenu.Portal>
                <DropdownMenu.SubContent sideOffset={4} collisionPadding={8} className={CONTENT_CLASS}>
                    <DropdownMenu.RadioGroup value={value} onValueChange={onValueChange}>
                        {children}
                    </DropdownMenu.RadioGroup>
                </DropdownMenu.SubContent>
            </DropdownMenu.Portal>
        </DropdownMenu.Sub>
    );
}

function RadioChoice({ value, children }: { value: string, children: ReactNode }) {
    return (
        <DropdownMenu.RadioItem value={value} className={ITEM_CLASS}>
            <span className="w-3.5 shrink-0">
                <DropdownMenu.ItemIndicator><Check size={14} /></DropdownMenu.ItemIndicator>
            </span>
            {children}
        </DropdownMenu.RadioItem>
    );
}

// The edit menu of one shift + role group: move the shift up / down the board, the line under it and its
// background colour, add / remove an extra row. Each part shows only when its handlers are given
export default function ShiftEditMenu({
    canRemove = false,
    onAddRow,
    onRemoveRow,
    onMoveUp,
    onMoveDown,
    moving = false,
    divider = 'auto',
    onDividerChange,
    color = null,
    onColorChange,
    saving = false,
}: {
    // The group has an extra empty row that can be removed
    canRemove?: boolean,
    onAddRow?: () => void,
    onRemoveRow?: () => void,
    // Missing at the top / bottom of the board
    onMoveUp?: () => void,
    onMoveDown?: () => void,
    // A move is being saved; the move items wait for it
    moving?: boolean,
    // The line under the shift; missing for the last shift, which has nothing under it
    divider?: ShiftDivider,
    onDividerChange?: (divider: ShiftDivider) => void,
    // Background hex, null for none
    color?: string | null,
    onColorChange?: (color: string | null) => void,
    // A look change is being saved; the look items wait for it
    saving?: boolean,
}) {
    const hasMoves = !!(onMoveUp || onMoveDown);
    const hasLook = !!(onDividerChange || onColorChange);

    // Portaled to <body>: inside the sticky label cell the menu was trapped in the cell's stacking
    // context, so the next rows' sticky cells painted over it and the scroll container clipped it
    return (
        <DropdownMenu.Root dir="rtl" modal={false}>
            <DropdownMenu.Trigger asChild>
                <IconButton
                    label="עריכת משמרת"
                    size="sm"
                    className="data-[state=open]:bg-slate-200 data-[state=open]:text-slate-700"
                >
                    <Pencil size={14} />
                </IconButton>
            </DropdownMenu.Trigger>

            <DropdownMenu.Portal>
                <DropdownMenu.Content align="start" sideOffset={4} collisionPadding={8} className={CONTENT_CLASS}>
                    {onMoveUp && (
                        <DropdownMenu.Item onSelect={onMoveUp} disabled={moving} className={ITEM_CLASS}>
                            <ArrowUp size={14} /> הזז למעלה
                        </DropdownMenu.Item>
                    )}
                    {onMoveDown && (
                        <DropdownMenu.Item onSelect={onMoveDown} disabled={moving} className={ITEM_CLASS}>
                            <ArrowDown size={14} /> הזז למטה
                        </DropdownMenu.Item>
                    )}
                    {hasMoves && hasLook && SEPARATOR}
                    {onDividerChange && (
                        <RadioSubMenu
                            icon={<SeparatorHorizontal size={14} />}
                            label="קו מתחת למשמרת"
                            value={divider}
                            onValueChange={value => onDividerChange(value as ShiftDivider)}
                            disabled={saving}
                        >
                            {SHIFT_DIVIDERS.map(({ value, label }) => (
                                <RadioChoice key={value} value={value}>
                                    {label}
                                    <span className="ms-auto w-8 ps-2" aria-hidden>
                                        <span className={`block w-full ${DIVIDER_PREVIEW[value]}`} />
                                    </span>
                                </RadioChoice>
                            ))}
                        </RadioSubMenu>
                    )}
                    {onColorChange && (
                        <RadioSubMenu
                            icon={<Palette size={14} />}
                            label="צבע רקע"
                            value={color ?? NO_COLOR}
                            onValueChange={value => onColorChange(value || null)}
                            disabled={saving}
                        >
                            <RadioChoice value={NO_COLOR}>
                                <span className="h-4 w-4 rounded border border-slate-300 bg-white" aria-hidden />
                                ללא צבע
                            </RadioChoice>
                            {SHIFT_COLORS.map(({ hex, label }) => (
                                <RadioChoice key={hex} value={hex}>
                                    <span
                                        className="h-4 w-4 rounded border border-slate-300"
                                        style={{ backgroundColor: toCssColor(hex) }}
                                        aria-hidden
                                    />
                                    {label}
                                </RadioChoice>
                            ))}
                        </RadioSubMenu>
                    )}
                    {(hasMoves || hasLook) && onAddRow && SEPARATOR}
                    {onAddRow && (
                        <DropdownMenu.Item onSelect={onAddRow} className={ITEM_CLASS}>
                            <Plus size={14} /> הוסף שורה
                        </DropdownMenu.Item>
                    )}
                    {onRemoveRow && canRemove && (
                        <DropdownMenu.Item
                            onSelect={onRemoveRow}
                            className="w-full flex items-center gap-2 px-3 py-1.5 text-sm text-red-600 outline-none cursor-pointer data-[highlighted]:bg-red-50 transition-colors whitespace-nowrap"
                        >
                            <Minus size={14} /> הסר שורה ריקה
                        </DropdownMenu.Item>
                    )}
                </DropdownMenu.Content>
            </DropdownMenu.Portal>
        </DropdownMenu.Root>
    );
}
