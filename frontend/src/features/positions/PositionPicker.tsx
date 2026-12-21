// src/features/positions/PositionPicker.tsx
import { Check } from 'lucide-react';
import type { Position, PositionRank } from '@/types';
import { toCssColor } from '@/lib/color';
import RankMedal from './RankMedal';
import { RANKS, RANK_HINT, RANK_LABEL } from './positionRank';

interface PositionPickerProps {
    // Active roles of the location, in display order
    positions: Position[];
    selectedIds: number[];
    primaryId: number | null;
    // The selected roles ranked other (never the primary); every other selected role is secondary
    otherIds: number[];
    onChange: (selectedIds: number[], primaryId: number | null, otherIds: number[]) => void;
    disabled?: boolean;
}

/**
 * Toggle chips for the roles an employee can fill. Each selected role shows three medals, its rank
 * to pick: I gold (primary, exactly one), II silver (secondary, the default) and III copper (other).
 * The first role selected becomes primary. When the primary is removed or moved down a rank, the
 * next selected role not ranked other takes over (or, when all are, the next one).
 */
export default function PositionPicker({
    positions, selectedIds, primaryId, otherIds, onChange, disabled = false,
}: PositionPickerProps) {
    /** The selected roles after `leaving` stops being primary: the new primary and the roles ranked other. */
    const passPrimary = (leaving: number, remaining: number[], other: number[]) => {
        const candidates = remaining.filter(id => id !== leaving);
        const next = candidates.find(id => !other.includes(id)) ?? candidates[0] ?? null;
        return { primary: next, other: other.filter(id => id !== next) };
    };

    const toggle = (positionId: number) => {
        if (selectedIds.includes(positionId)) {
            const remaining = selectedIds.filter(id => id !== positionId);
            const other = otherIds.filter(id => id !== positionId);
            if (primaryId === positionId) {
                const next = passPrimary(positionId, remaining, other);
                onChange(remaining, next.primary, next.other);
            } else {
                onChange(remaining, primaryId, other);
            }
        } else {
            onChange([...selectedIds, positionId], primaryId ?? positionId, otherIds);
        }
    };

    const setRank = (positionId: number, rank: PositionRank) => {
        const other = otherIds.filter(id => id !== positionId);
        if (rank === 'primary') {
            onChange(selectedIds, positionId, other);
            return;
        }
        const nextOther = rank === 'other' ? [...other, positionId] : other;
        if (primaryId === positionId) {
            const next = passPrimary(positionId, selectedIds, nextOther);
            onChange(selectedIds, next.primary, next.other);
        } else {
            onChange(selectedIds, primaryId, nextOther);
        }
    };

    if (positions.length === 0) {
        return <p className="text-xs text-slate-500">לא הוגדרו תפקידים באתר. אפשר להוסיף אותם בהגדרות אתר.</p>;
    }

    return (
        <div className="flex flex-wrap gap-2">
            {positions.map(position => {
                const isSelected = selectedIds.includes(position.id);
                const current: PositionRank = primaryId === position.id
                    ? 'primary'
                    : otherIds.includes(position.id) ? 'other' : 'secondary';
                // A single role is always the primary
                const isOnlyRole = isSelected && selectedIds.length === 1;
                const color = toCssColor(position.color);
                return (
                    <div
                        key={position.id}
                        className={`flex items-center rounded-full border text-sm transition ${isSelected ? 'shadow-sm' : 'bg-white border-slate-300 text-slate-600'}`}
                        style={isSelected ? { borderColor: color, backgroundColor: `${color}26` } : undefined}
                    >
                        <button
                            type="button"
                            disabled={disabled}
                            onClick={() => toggle(position.id)}
                            aria-pressed={isSelected}
                            className="flex items-center gap-1 ps-3 pe-2 py-1 rounded-full disabled:opacity-50"
                        >
                            {isSelected && <Check size={14} />}
                            {position.name}
                        </button>
                        {isSelected && (
                            <div role="radiogroup" aria-label={`דרגת ${position.name}`} className="flex items-center gap-0.5 pe-1.5">
                                {RANKS.map(rank => {
                                    const isCurrent = current === rank;
                                    return (
                                        <button
                                            key={rank}
                                            type="button"
                                            role="radio"
                                            aria-checked={isCurrent}
                                            aria-label={RANK_LABEL[rank]}
                                            title={isOnlyRole && rank !== 'primary' ? 'תפקיד יחיד הוא תמיד הראשי' : RANK_HINT[rank]}
                                            disabled={disabled || (isOnlyRole && rank !== 'primary')}
                                            onClick={() => { if (!isCurrent) setRank(position.id, rank); }}
                                            className="rounded-full transition hover:scale-110 disabled:cursor-default disabled:hover:scale-100"
                                        >
                                            <RankMedal rank={rank} muted={!isCurrent} />
                                        </button>
                                    );
                                })}
                            </div>
                        )}
                    </div>
                );
            })}
        </div>
    );
}
