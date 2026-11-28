"""
risk.py - the weather risk engine (Step 1)

This file answers ONE question:
    "Given the weather at a single checkpoint and the weight of the load,
     how risky is it for the truck to drive there?"

It is plain Python on purpose: no Django, no API calls. That makes it easy to
test and easy to read. Later steps (routes, API, map) just call these functions.

Units used everywhere in this file:
    wind  -> mph
    rain  -> inches per hour
    snow  -> inches per hour
    load  -> pounds (lb)
"""

from dataclasses import dataclass, field
from enum import IntEnum


# ---------------------------------------------------------------------------
# 1. Risk levels
# ---------------------------------------------------------------------------
# IntEnum = an enum whose members are also real integers.
# Why I like it here: LOW < HIGH works, and max(...) works, so "pick the worst
# condition" is just max(). The numbers 0-4 also double as a risk score when
# we calculate the average risk of a route later.
class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self):
        # NO_TRAVEL -> "No Travel"  (nice text for the UI)
        return self.name.replace("_", " ").title()


# ---------------------------------------------------------------------------
# 2. Threshold tables (copied from the assessment PDF)
# ---------------------------------------------------------------------------
# Each dict says: "the value must reach THIS number to be at THIS level".
# Anything below the Moderate number is Low.
#
#   Wind: <25 Low | 25-34 Moderate | 35-44 High | 45-54 Severe | >=55 No Travel
WIND_CUTOFFS = {
    RiskLevel.MODERATE: 25,
    RiskLevel.HIGH: 35,
    RiskLevel.SEVERE: 45,
    RiskLevel.NO_TRAVEL: 55,
}

#   Rain: <0.10 Low | 0.10-0.25 Moderate | 0.25-0.50 High | 0.50-1.00 Severe | >1.00 No Travel
RAIN_CUTOFFS = {
    RiskLevel.MODERATE: 0.10,
    RiskLevel.HIGH: 0.25,
    RiskLevel.SEVERE: 0.50,
    RiskLevel.NO_TRAVEL: 1.00,
}

#   Snow: <0.5 Low | 0.5-1.0 Moderate | 1.0-2.0 High | 2.0-3.0 Severe | >3.0 No Travel
SNOW_CUTOFFS = {
    RiskLevel.MODERATE: 0.5,
    RiskLevel.HIGH: 1.0,
    RiskLevel.SEVERE: 2.0,
    RiskLevel.NO_TRAVEL: 3.0,
}

# Load rules (also from the PDF)
HEAVY_LOAD_FOR_SEVERE_WIND_LB = 30_000   # 45-54 mph and MORE than this -> No Travel
HEAVY_LOAD_FOR_HIGH_WIND_LB = 40_000     # 35-44 mph and MORE than this -> Severe


# ---------------------------------------------------------------------------
# 3. Classify a single number (wind OR rain OR snow)
# ---------------------------------------------------------------------------
# The PDF table has overlapping edges, e.g. rain "0.10-0.25" and "0.25-0.50"
# both contain 0.25. My decision: when a value sits exactly on a boundary, it
# goes to the HIGHER (safer-for-the-driver) level.
#
# The one exception is where the PDF itself uses a strict symbol:
# rain "> 1.00" and snow "> 3.0" for No Travel. So exactly 1.00 in/hr of rain
# is still Severe, and only values ABOVE 1.00 are No Travel.
# Wind uses ">= 55", so exactly 55 mph is No Travel.
def classify_value(value, cutoffs, no_travel_is_strict=False):
    level = RiskLevel.LOW

    # Walk up the ladder: every cutoff we reach bumps the level up one step.
    for candidate in (RiskLevel.MODERATE, RiskLevel.HIGH, RiskLevel.SEVERE):
        if value >= cutoffs[candidate]:
            level = candidate

    # No Travel is checked separately because its comparison can be > or >=
    no_travel_cutoff = cutoffs[RiskLevel.NO_TRAVEL]
    if no_travel_is_strict:
        if value > no_travel_cutoff:
            level = RiskLevel.NO_TRAVEL
    else:
        if value >= no_travel_cutoff:
            level = RiskLevel.NO_TRAVEL

    return level


# Three small wrappers so the rest of the code reads nicely.
def classify_wind(wind_mph):
    return classify_value(wind_mph, WIND_CUTOFFS, no_travel_is_strict=False)


def classify_rain(rain_in_hr):
    return classify_value(rain_in_hr, RAIN_CUTOFFS, no_travel_is_strict=True)


def classify_snow(snow_in_hr):
    return classify_value(snow_in_hr, SNOW_CUTOFFS, no_travel_is_strict=True)


# ---------------------------------------------------------------------------
# 4. Load rules (heavier trucks get pushed up a level in strong wind)
# ---------------------------------------------------------------------------
# Returns the wind level AFTER the load rules, plus a text note if a rule fired.
#
#   >= 55 mph              -> No Travel for any load (already in the wind table)
#   45-54 mph and > 30,000 -> No Travel
#   35-44 mph and > 40,000 -> Severe
#
# Note: ">" means exactly 30,000 lb or exactly 40,000 lb does NOT trigger.
def apply_load_rules(wind_mph, load_lbs, wind_level):
    if 45 <= wind_mph < 55 and load_lbs > HEAVY_LOAD_FOR_SEVERE_WIND_LB:
        return RiskLevel.NO_TRAVEL, (
            f"Load rule: {load_lbs:,.0f} lb in {wind_mph:.0f} mph wind -> No Travel"
        )

    if 35 <= wind_mph < 45 and load_lbs > HEAVY_LOAD_FOR_HIGH_WIND_LB:
        return RiskLevel.SEVERE, (
            f"Load rule: {load_lbs:,.0f} lb in {wind_mph:.0f} mph wind -> Severe"
        )

    # No rule fired, keep the level from the table.
    return wind_level, None


# ---------------------------------------------------------------------------
# 5. Put it together: risk at one checkpoint
# ---------------------------------------------------------------------------
# A dataclass is a class that mostly just holds data. Python writes the
# __init__ for us. `field(default_factory=list)` gives every object its OWN
# empty list (a plain `= []` would be shared between all objects - a classic bug).
@dataclass
class CheckpointRisk:
    level: RiskLevel            # the final answer (worst of everything)
    wind_level: RiskLevel       # wind level after the load rules
    rain_level: RiskLevel
    snow_level: RiskLevel
    reasons: list = field(default_factory=list)  # human-readable notes for the UI


def assess_checkpoint(wind_mph, rain_in_hr, snow_in_hr, load_lbs):
    """
    Overall risk = the WORST of wind, rain and snow (after load rules).
    Example: wind Low + rain Moderate + snow High -> overall High.
    """
    # Weather can't be negative and neither can a load, so fail loudly
    # instead of quietly returning a wrong answer.
    if min(wind_mph, rain_in_hr, snow_in_hr, load_lbs) < 0:
        raise ValueError("wind, rain, snow and load must not be negative")

    wind_level = classify_wind(wind_mph)
    rain_level = classify_rain(rain_in_hr)
    snow_level = classify_snow(snow_in_hr)

    # Heavy loads can bump the wind level up.
    wind_level, load_note = apply_load_rules(wind_mph, load_lbs, wind_level)

    # Build the explanation list (only mention things that are not Low).
    reasons = []
    if wind_level > RiskLevel.LOW:
        reasons.append(f"Wind {wind_mph:.0f} mph: {wind_level.label}")
    if rain_level > RiskLevel.LOW:
        reasons.append(f"Rain {rain_in_hr:.2f} in/hr: {rain_level.label}")
    if snow_level > RiskLevel.LOW:
        reasons.append(f"Snow {snow_in_hr:.2f} in/hr: {snow_level.label}")
    if load_note:
        reasons.append(load_note)

    # max() works because RiskLevel is an IntEnum.
    overall = max(wind_level, rain_level, snow_level)

    return CheckpointRisk(
        level=overall,
        wind_level=wind_level,
        rain_level=rain_level,
        snow_level=snow_level,
        reasons=reasons,
    )
