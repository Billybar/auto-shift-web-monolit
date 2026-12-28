// src/features/constraints/components/ConstraintsGrid.tsx
import type { ConstraintType } from '@/types';
import type { BoardRow } from '@/features/constraints/hooks/boardRows';
import { cellMark } from '@/features/constraints/hooks/cellMarks';
import Spinner from '@/components/ui/Spinner';

export interface GridColumn {
    key: string;
    title: string;
    subtitle?: string;
}

interface ConstraintsGridProps {
    columns: GridColumn[];
    rows: BoardRow[];
    isLoading: boolean;
    isLoadingShifts: boolean;
    getType: (columnKey: string, groupId: number) => ConstraintType | undefined;
    // The employee can work the cell as a long (12-hour) shift
    isLong: (columnKey: string, groupId: number) => boolean;
    // A tap sets the long mark, not the constraint: cells are on/off, and "cannot work" ones are locked
    longMode: boolean;
    onToggle: (columnKey: string, groupId: number) => void;
}

/**
 * The constraints board: one row per board row (group), one column per day. Used for a week
 * (columns are dates) and for the default week (columns are days of the week).
 */
export default function ConstraintsGrid({
    columns,
    rows,
    isLoading,
    isLoadingShifts,
    getType,
    isLong,
    longMode,
    onToggle,
}: ConstraintsGridProps) {
    const isOverlayLoading = isLoading || isLoadingShifts;

    return (
        /* The days row stays in view while the rows scroll. On wide screens the grid has its natural height and
           the parent (page main / modal body) scrolls: overflow-clip, unlike auto or hidden, lets the header
           stick to that parent. Narrow screens also scroll sideways, so there the grid scrolls by itself */
        <div className="max-h-[70vh] overflow-auto lg:max-h-none lg:overflow-clip border border-slate-300 rounded-xl mb-4 shadow-sm relative">
            {isOverlayLoading && (
                <div className="absolute inset-0 bg-white/70 flex justify-center items-center z-20 backdrop-blur-sm">
                    <Spinner size="md" />
                </div>
            )}

            <table className="w-full text-center table-fixed border-collapse min-w-[700px]">
                {/* The white shadow hides rows in the parent's 16px padding, above the stuck header (a bit taller, for the borders) */}
                <thead className="sticky top-0 z-10 bg-slate-800 text-white shadow-[0_-20px_0_0_white]">
                    <tr>
                        <th className="w-24 p-3 border border-slate-700 font-semibold">משמרת</th>
                        {columns.map((column) => (
                            <th key={column.key} className="p-2 border border-slate-700 font-medium">
                                <div className="text-sm">{column.title}</div>
                                {column.subtitle && (
                                    <div className="text-xs text-slate-300 font-light">{column.subtitle}</div>
                                )}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {rows.length === 0 && !isLoadingShifts ? (
                        <tr>
                            <td colSpan={columns.length + 1} className="p-8 text-center text-slate-500">
                                לא הוגדרו משמרות לסניף זה.
                            </td>
                        </tr>
                    ) : (
                        rows.map((row) => (
                            <tr key={row.groupId}>
                                <td className="p-2 bg-slate-100 font-bold text-slate-700 border border-slate-300">
                                    <div>{row.label}</div>
                                    <div className="text-xs text-slate-500 font-normal mt-0.5">{row.hours}</div>
                                </td>
                                {columns.map((column) => {
                                    const type = getType(column.key, row.groupId);
                                    const long = isLong(column.key, row.groupId);
                                    const cell = cellMark(type, long);
                                    const isLocked = longMode && type === 'cannot_work';
                                    return (
                                        <td key={`${column.key}-${row.groupId}`} className="border border-slate-300 p-1 bg-slate-50">
                                            <button
                                                onClick={() => onToggle(column.key, row.groupId)}
                                                disabled={isOverlayLoading || isLocked}
                                                aria-pressed={longMode ? long && !isLocked : undefined}
                                                className={`w-full h-12 rounded flex items-center justify-center transition border border-transparent select-none cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed ${cell.boardClasses}`}
                                            >
                                                {cell.label}
                                            </button>
                                        </td>
                                    );
                                })}
                            </tr>
                        ))
                    )}
                </tbody>
            </table>
        </div>
    );
}
