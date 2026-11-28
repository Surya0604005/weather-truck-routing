"""
recommend.py - turn checkpoint risks into route statistics, then pick the best route (Step 2)

Pure Python again (no Django, no API calls) so it is easy to test.

The assessment says to prefer, in this order:
    1. Fewest Severe miles
    2. Fewest High miles
    3. Lowest average risk
    4. Shortest travel time

Python can compare tuples in exactly that "first this, then that" way, so a
sort key like (severe_miles, high_miles, avg_risk, duration) does the job.

Two decisions I made (both explained in the README):
  * "Severe miles" counts Severe AND No Travel miles. No Travel is worse than
    Severe, so it must never look better.
  * A route with ANY No Travel miles is ranked below every route without any.
    "No Travel" literally means don't drive there.
"""

from dataclasses import dataclass

from .risk import RiskLevel


@dataclass
class RouteStats:
    total_miles: float
    duration_s: float
    miles_by_level: dict      # {0: miles of Low, 1: miles of Moderate, ... 4: miles of No Travel}
    severe_miles: float       # Severe + No Travel
    high_miles: float         # High only
    no_travel_miles: float
    avg_risk: float           # 0.0 (all Low) to 4.0 (all No Travel), weighted by miles
    worst_level: int


def build_stats(segments, duration_s):
    """
    segments = list of (risk_level, miles_covered), one per checkpoint.
    Returns a RouteStats.
    """
    miles_by_level = {int(level): 0.0 for level in RiskLevel}
    for level, miles in segments:
        miles_by_level[int(level)] += miles

    total = sum(miles_by_level.values())
    weighted = sum(level * miles for level, miles in miles_by_level.items())

    return RouteStats(
        total_miles=total,
        duration_s=duration_s,
        miles_by_level=miles_by_level,
        severe_miles=miles_by_level[RiskLevel.SEVERE] + miles_by_level[RiskLevel.NO_TRAVEL],
        high_miles=miles_by_level[RiskLevel.HIGH],
        no_travel_miles=miles_by_level[RiskLevel.NO_TRAVEL],
        avg_risk=weighted / total if total > 0 else 0.0,
        worst_level=max((int(level) for level, _ in segments), default=0),
    )


def sort_key(stats):
    """
    Smaller key = better route.
    I round so tiny floating point noise (12.0000001 vs 12.0) can't decide a winner.
    """
    return (
        stats.no_travel_miles > 0,        # False (0) sorts before True (1)
        round(stats.severe_miles, 1),
        round(stats.high_miles, 1),
        round(stats.avg_risk, 3),
        round(stats.duration_s),
    )


def rank_routes(stats_list):
    """
    Returns route indexes from best to worst.
    The index is added to the key so a perfect tie always gives the same answer.
    """
    return sorted(range(len(stats_list)), key=lambda i: sort_key(stats_list[i]) + (i,))


# ---------------------------------------------------------------------------
# Explaining the choice in plain English (shown in the UI)
# ---------------------------------------------------------------------------
def _fmt_minutes(minutes):
    minutes = int(round(minutes))
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours} h {mins} min"
    if hours:
        return f"{hours} h"
    return f"{mins} min"


def _first_difference(best, other, other_name):
    """Walk the same criteria as sort_key and report the first one that differs."""
    if (best.no_travel_miles > 0) != (other.no_travel_miles > 0):
        return (f"it avoids stretches rated No Travel "
                f"({other.no_travel_miles:.0f} mi on {other_name})")
    if round(best.severe_miles, 1) != round(other.severe_miles, 1):
        return (f"it has the fewest Severe-or-worse miles "
                f"({best.severe_miles:.0f} vs {other.severe_miles:.0f} on {other_name})")
    if round(best.high_miles, 1) != round(other.high_miles, 1):
        return (f"it has the fewest High-risk miles "
                f"({best.high_miles:.0f} vs {other.high_miles:.0f} on {other_name})")
    if round(best.avg_risk, 3) != round(other.avg_risk, 3):
        return (f"it has the lowest average risk "
                f"({best.avg_risk:.2f} vs {other.avg_risk:.2f} on {other_name})")
    if round(best.duration_s) != round(other.duration_s):
        faster_by = _fmt_minutes((other.duration_s - best.duration_s) / 60)
        return f"weather risk is the same and it is {faster_by} faster than {other_name}"
    return "it ties with the other routes on every measure"


def explain_choice(order, stats_list, names):
    """One or two sentences saying why the top-ranked route won."""
    best_i = order[0]
    if len(order) == 1:
        return f"{names[best_i]} is the only route available."

    runner_up_i = order[1]
    reason = _first_difference(stats_list[best_i], stats_list[runner_up_i], names[runner_up_i])
    text = f"{names[best_i]} is recommended because {reason}."

    # If the winner isn't the quickest, be honest about the time it costs.
    fastest_i = min(range(len(stats_list)), key=lambda i: stats_list[i].duration_s)
    if fastest_i != best_i:
        extra = (stats_list[best_i].duration_s - stats_list[fastest_i].duration_s) / 60
        text += f" It takes {_fmt_minutes(extra)} longer than the fastest route ({names[fastest_i]})."
    return text
