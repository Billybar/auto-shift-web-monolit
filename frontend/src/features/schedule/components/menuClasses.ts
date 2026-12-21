// src/features/schedule/components/menuClasses.ts
// The look of the schedule page's small dropdown menus (the sidebar's sort and role filter), as in ShiftEditMenu

export const MENU_CLASS = 'z-50 min-w-36 bg-white border border-slate-200 rounded-lg shadow-lg py-1';

export const MENU_ITEM_CLASS =
    'w-full flex items-center gap-2 px-3 py-1.5 text-sm text-slate-700 outline-none cursor-pointer ' +
    'data-[highlighted]:bg-slate-100 data-[disabled]:opacity-50 data-[disabled]:cursor-default transition-colors whitespace-nowrap';
