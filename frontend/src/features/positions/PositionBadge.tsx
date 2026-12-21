// src/features/positions/PositionBadge.tsx
import type { Position, PositionRank } from '@/types';
import { toCssColor } from '@/lib/color';
import RankMedal from './RankMedal';
import { RANK_LABEL } from './positionRank';

interface PositionBadgeProps {
    position: Position;
    // The employee's rank for this role, when the badge shows one of their roles
    rank?: PositionRank;
    size?: 'xs' | 'sm';
    className?: string;
}

/**
 * A role's name on a tinted pill in the role's color. Archived roles are struck through. With a
 * rank, the employee's rank for the role leads as a medal: I gold, II silver, III copper.
 */
export default function PositionBadge({ position, rank, size = 'sm', className = '' }: PositionBadgeProps) {
    const color = toCssColor(position.color);
    const sizeClass = size === 'xs' ? 'text-[10px] px-1.5 py-0' : 'text-xs px-2 py-0.5';

    return (
        <span
            className={`inline-flex items-center gap-1 rounded-full border font-medium whitespace-nowrap ${sizeClass} ${position.is_active ? '' : 'line-through opacity-60'} ${className}`}
            // 8-digit hex: the role color at ~15% for the fill
            style={{ borderColor: color, backgroundColor: `${color}26`, color: '#1e293b' }}
            title={position.is_active ? (rank ? `${position.name} (תפקיד ${RANK_LABEL[rank]})` : position.name) : `${position.name} (בארכיון)`}
        >
            {rank && <RankMedal rank={rank} size={size === 'xs' ? 'xs' : 'sm'} />}
            {position.name}
        </span>
    );
}
