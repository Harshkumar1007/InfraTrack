import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .models import DailyProgressLog, ScheduleActivity

STOPWORDS = {
    'the',
    'and',
    'for',
    'of',
    'on',
    'in',
    'to',
    'with',
    'at',
    'by',
    'work',
    'works',
    'activity',
    'completed',
    'progress',
    'done',
}


@dataclass(frozen=True)
class CandidateMatch:
    activity: ScheduleActivity
    confidence: float
    method: str
    reason: str


@dataclass(frozen=True)
class ScheduleMatchResult:
    activity: ScheduleActivity | None
    confidence: float
    method: str
    needs_review: bool
    reason: str
    candidates: tuple[CandidateMatch, ...] = ()


def _normalize(text: str) -> str:
    return re.sub(r'[^a-z0-9\s\-]', ' ', (text or '').lower()).strip()


def _tokens(text: str) -> set[str]:
    words = {w for w in re.split(r'[\s\-_]+', _normalize(text)) if len(w) > 1 and w not in STOPWORDS}
    return words


def link_progress_to_activity(
    project,
    activity_ref: str = '',
    raw_text: str = '',
) -> ScheduleMatchResult:
    """
    Match a daily execution update to a project's ScheduleActivity using:
    1) Exact activity_id / wbs_code lookup.
    2) Intelligent text similarity against activity name and description.
    Uncertain or ambiguous matches are flagged with needs_review=True.
    """
    activities = list(project.activities.all())
    if not activities:
        return ScheduleMatchResult(
            activity=None,
            confidence=0.0,
            method=DailyProgressLog.MatchMethod.UNMATCHED,
            needs_review=True,
            reason='Project has no planned schedule activities to link against.',
        )

    ref_clean = (activity_ref or '').strip().upper()
    combined_upper = f'{ref_clean} {(raw_text or "").upper()}'

    # 1. Exact Activity ID / WBS Code matching
    for act in activities:
        codes = [c.strip().upper() for c in (act.activity_id, act.wbs_code) if c and c.strip()]
        for code in codes:
            if ref_clean and ref_clean == code:
                reason = f'Exact activity ID match ({code}).'
                return ScheduleMatchResult(
                    activity=act,
                    confidence=1.0,
                    method=DailyProgressLog.MatchMethod.EXACT_ID,
                    needs_review=False,
                    reason=reason,
                    candidates=(
                        CandidateMatch(
                            activity=act,
                            confidence=1.0,
                            method=DailyProgressLog.MatchMethod.EXACT_ID,
                            reason=reason,
                        ),
                    ),
                )
            if re.search(rf'(?<![A-Z0-9\-]){re.escape(code)}(?![A-Z0-9\-])', combined_upper):
                reason = f'Matched activity ID "{code}" in progress text.'
                return ScheduleMatchResult(
                    activity=act,
                    confidence=0.98,
                    method=DailyProgressLog.MatchMethod.EXACT_ID,
                    needs_review=False,
                    reason=reason,
                    candidates=(
                        CandidateMatch(
                            activity=act,
                            confidence=0.98,
                            method=DailyProgressLog.MatchMethod.EXACT_ID,
                            reason=reason,
                        ),
                    ),
                )

    # 2. Intelligent text matching (token overlap + sequence similarity)
    query_str = _normalize(f'{activity_ref} {raw_text}')
    query_tokens = _tokens(query_str)
    if not query_str:
        return ScheduleMatchResult(
            activity=None,
            confidence=0.0,
            method=DailyProgressLog.MatchMethod.UNMATCHED,
            needs_review=True,
            reason='No activity ID or descriptive text provided.',
        )

    scored = []
    for act in activities:
        name_norm = _normalize(act.name)
        desc_norm = _normalize(f'{act.name} {act.description}')
        act_tokens = _tokens(desc_norm)

        name_seq = SequenceMatcher(None, query_str, name_norm).ratio()
        full_seq = SequenceMatcher(None, query_str, desc_norm).ratio()
        seq_score = max(name_seq, full_seq)

        if query_tokens and act_tokens:
            intersection = query_tokens & act_tokens
            union = query_tokens | act_tokens
            jaccard = len(intersection) / len(union)
            coverage = len(intersection) / min(len(query_tokens), len(act_tokens))
            token_score = 0.45 * jaccard + 0.55 * coverage
        else:
            token_score = 0.0

        substring_bonus = 0.15 if (name_norm and (name_norm in query_str or query_str in name_norm)) else 0.0
        combined_score = min(1.0, round(0.55 * token_score + 0.45 * seq_score + substring_bonus, 3))
        scored.append((combined_score, act))

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_act = scored[0]
    runner_up_score = scored[1][0] if len(scored) > 1 else 0.0

    top_candidates = tuple(
        CandidateMatch(
            activity=cand_act,
            confidence=cand_score,
            method=(
                DailyProgressLog.MatchMethod.TEXT_HIGH
                if idx == 0 and cand_score >= 0.72 and (cand_score - runner_up_score) >= 0.12
                else (
                    DailyProgressLog.MatchMethod.TEXT_UNCERTAIN
                    if cand_score >= 0.32
                    else DailyProgressLog.MatchMethod.UNMATCHED
                )
            ),
            reason=f'Text similarity {int(cand_score * 100)}%.',
        )
        for idx, (cand_score, cand_act) in enumerate(scored[:3])
        if cand_score > 0.0
    )

    if best_score >= 0.72 and (best_score - runner_up_score) >= 0.12:
        return ScheduleMatchResult(
            activity=best_act,
            confidence=best_score,
            method=DailyProgressLog.MatchMethod.TEXT_HIGH,
            needs_review=False,
            reason=f'High-confidence text match ({int(best_score * 100)}%).',
            candidates=top_candidates,
        )

    if best_score >= 0.32:
        return ScheduleMatchResult(
            activity=best_act,
            confidence=best_score,
            method=DailyProgressLog.MatchMethod.TEXT_UNCERTAIN,
            needs_review=True,
            reason=f'Uncertain match ({int(best_score * 100)}% confidence) — requires review.',
            candidates=top_candidates,
        )

    return ScheduleMatchResult(
        activity=None,
        confidence=best_score,
        method=DailyProgressLog.MatchMethod.UNMATCHED,
        needs_review=True,
        reason='Low confidence match — manual activity assignment required.',
        candidates=top_candidates,
    )
