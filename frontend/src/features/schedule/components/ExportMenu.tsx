// src/features/schedule/components/ExportMenu.tsx
import { ChevronDown, Upload } from 'lucide-react';
import { DropdownMenu } from 'radix-ui';

import Button from '@/components/ui/Button';

const ITEM_CLASS = 'flex flex-col px-3 py-2 text-sm text-slate-700 outline-none cursor-pointer transition-colors data-[highlighted]:bg-slate-100 data-[disabled]:cursor-default';

export interface ExportMenuProps {
    onExportToYalam: () => void;
    // Why the export to Yalam can't run now (no Yalam unit), shown under its name
    yalamDisabledReason: string | null;
    // Onto Mishmarot's board, through the browser extension
    onExportToMishmarot: () => void;
    disabled?: boolean;
}

/** The export button, and the menu of systems the week's schedule can go to. */
export default function ExportMenu({ onExportToYalam, yalamDisabledReason, onExportToMishmarot, disabled }: ExportMenuProps) {
    return (
        <DropdownMenu.Root dir="rtl" modal={false}>
            <DropdownMenu.Trigger asChild>
                <Button disabled={disabled} className="bg-cyan-600 text-white hover:bg-cyan-700 focus-visible:ring-cyan-500">
                    <Upload size={18} />
                    ייצוא
                    <ChevronDown size={16} />
                </Button>
            </DropdownMenu.Trigger>

            <DropdownMenu.Portal>
                <DropdownMenu.Content
                    align="end"
                    sideOffset={4}
                    collisionPadding={8}
                    className="z-50 min-w-[var(--radix-dropdown-menu-trigger-width)] max-w-64 rounded-lg border border-slate-200 bg-white py-1 shadow-lg"
                >
                    <DropdownMenu.Item onSelect={onExportToYalam} disabled={!!yalamDisabledReason} className={ITEM_CLASS}>
                        <span className={yalamDisabledReason ? 'text-slate-400' : undefined}>ל-Yalam</span>
                        {yalamDisabledReason && <span className="text-xs text-slate-500">{yalamDisabledReason}</span>}
                    </DropdownMenu.Item>
                    <DropdownMenu.Item onSelect={onExportToMishmarot} className={ITEM_CLASS}>
                        ל-Mishmarot
                    </DropdownMenu.Item>
                </DropdownMenu.Content>
            </DropdownMenu.Portal>
        </DropdownMenu.Root>
    );
}
