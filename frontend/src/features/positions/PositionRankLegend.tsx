// src/features/positions/PositionRankLegend.tsx
import RankMedal from './RankMedal';
import { RANKS, RANK_HINT } from './positionRank';

/** What the medals of the role picker mean: I gold primary, II silver secondary, III copper other. */
export default function PositionRankLegend() {
    return (
        <ul aria-label="דרגות תפקיד" className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
            {RANKS.map(rank => (
                <li key={rank} className="inline-flex items-center gap-1">
                    <RankMedal rank={rank} size="sm" />
                    {RANK_HINT[rank]}
                </li>
            ))}
        </ul>
    );
}
