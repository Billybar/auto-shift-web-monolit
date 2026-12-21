// src/features/positions/RankMedal.tsx
import type { PositionRank } from '@/types';
import { RANK_SYMBOL } from './positionRank';

// The ring and fill of each medal: I gold, II silver, III copper
const METAL_CLASS: Record<PositionRank, string> = {
    primary: 'border-amber-500 bg-amber-100 text-amber-900',
    secondary: 'border-slate-400 bg-slate-100 text-slate-700',
    other: 'border-orange-700 bg-orange-100 text-orange-900',
};

// Sized so "III" fits inside the ring
const SIZE_CLASS = {
    xs: 'h-3.5 w-3.5 text-[7px] border',
    sm: 'h-[18px] w-[18px] text-[8px] border-[1.5px]',
    md: 'h-6 w-6 text-[10px] border-2',
};

interface RankMedalProps {
    rank: PositionRank;
    size?: keyof typeof SIZE_CLASS;
    // An option not chosen: a plain grey ring
    muted?: boolean;
}

/** A rank's Roman numeral in a metal ring: I gold (primary), II silver (secondary), III copper (other). Decorative. */
export default function RankMedal({ rank, size = 'md', muted = false }: RankMedalProps) {
    const colors = muted ? 'border-slate-200 bg-white text-slate-400' : METAL_CLASS[rank];
    return (
        <span
            aria-hidden="true"
            className={`inline-flex shrink-0 items-center justify-center rounded-full font-serif font-bold leading-none tracking-tighter ${SIZE_CLASS[size]} ${colors}`}
        >
            {RANK_SYMBOL[rank]}
        </span>
    );
}
