"""Generate the surveys table: NPS every ~6 months, CSAT after some resolved tickets, CES once."""

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta

from .constants import (
    ANSWER_HOUR_RANGE,
    ANSWER_MORNING_HOUR_RANGE,
    CES_HIGH_EFFORT_MIN,
    CES_LOW_EFFORT_MAX,
    CES_RANGE_BY_STORY,
    CES_WEEKS_AFTER_GO_LIVE_RANGE,
    CONTACT_ROLES_BY_TYPE,
    CSAT_BASE_RANGE_BY_STORY,
    CSAT_CHAMPION_LOSS_AFTER_EVENT_RANGE,
    CSAT_CHAMPION_LOSS_BEFORE_EVENT_RANGE,
    CSAT_GOOD_MIN,
    CSAT_LOW_SCORE_MAX,
    CSAT_RESPONSE_HOURS_RANGE,
    CSAT_SHARE_OF_RESOLVED_TICKETS,
    COMMENT_SHARE_DEFAULT,
    COMMENT_SHARE_LOW_SCORE,
    FEATURE_NAMES_BY_TYPE,
    IT_MANAGER_ROLE,
    NPS_CHAMPION_LOSS_AFTER_EVENT_RANGE,
    NPS_FIRST_MONTHS_AFTER_GO_LIVE,
    NPS_INTERVAL_MONTHS,
    NPS_LOW_ENGAGEMENT_RANGE_AFTER,
    NPS_LOW_ENGAGEMENT_RANGE_BEFORE,
    NPS_LOW_SCORE_MAX,
    NPS_PROMOTER_MIN,
    NPS_RANGE_BY_STORY,
    NPS_RESPONDENT_IS_CONTACT_ROLE_SHARE,
)

# NPS: relationship-level, reflects the story. Each pool is for one (story-flavor, bucket) combination.
NPS_DEFAULT_GOOD = [  # promoter, praise — healthy, and champion_loss/low_engagement before their trigger
    "We really like the {feature}.",
    "The {feature} has made things much easier for us.",
    "Big fan of the {feature} especially.",
    "The {feature} works great for us.",
    "Really happy with how the {feature} turned out.",
]
NPS_DEFAULT_NEUTRAL = [  # passive, generic
    "It does what we need, nothing more to add.",
    "No real complaints, but nothing stands out either.",
    "It's okay, we mostly use the basics.",
    "Works fine, a few things could be smoother.",
    "Does the job without any issues.",
]
NPS_GENERIC_DETRACTOR = [  # fallback, only reached if a range changes and lands in detractor unexpectedly
    "We're not very satisfied with it overall.",
    "There are several things we're unhappy with.",
    "It hasn't quite met our expectations.",
    "We've had some frustrations we'd like addressed.",
    "Not performing as well as we'd hoped.",
]
NPS_PRICE_SENSITIVE_DETRACTOR = [
    "It's a good product, but the price feels high for what we use.",
    "We like it, though we're reconsidering because of the cost.",
    "Good software, but getting expensive for a business our size.",
    "The price is becoming hard to justify for us.",
    "We're not sure the cost is worth it for what we actually use.",
]
NPS_PRICE_SENSITIVE_PASSIVE = [
    "It's fine, though we do keep an eye on the cost.",
    "Does the job, but we think about the price sometimes.",
    "No major complaints, the price is just a bit on the higher side.",
    "Good enough for now, though not cheap.",
    "It works for us, the price is just something we notice.",
]
NPS_LOW_ADOPTION_DETRACTOR = [
    "It's too complicated for our team right now.",
    "We could really use more training on this.",
    "Not sure we're using it right — feels like a lot to learn.",
    "We struggle to get the most out of it.",
    "Too many features we don't know how to use yet.",
]
NPS_LOW_ENGAGEMENT_DETRACTOR = [
    "We haven't had much time to use this lately.",
    "Things have been busy, we barely log in anymore.",
    "Honestly we've fallen out of the habit of using it.",
    "We don't check it as often as we probably should.",
    "It's been a while since we really used this actively.",
]
NPS_CHAMPION_LOSS_AFTER_DETRACTOR = [
    "Our manager left, and nobody really knows the system anymore.",
    "We lost our go-to person for this software, it's been a struggle since.",
    "Since the person who set this up left, we're a bit lost with it.",
    "Nobody on the team really knows how to use this properly anymore.",
    "We've struggled since our main contact for this left.",
]

# CSAT: about this one support interaction, not story-dependent
CSAT_GOOD_COMMENTS = [
    "Quick and friendly help, thank you!",
    "Solved right away, great support.",
    "Support got back to us fast and sorted it out.",
    "Really happy with how quickly this was handled.",
    "Friendly and efficient, no complaints at all.",
]
CSAT_NEUTRAL_COMMENTS = [
    "It got resolved, took a bit of back and forth.",
    "Okay experience, nothing special.",
    "Issue got fixed eventually.",
    "Average support experience overall.",
    "It was resolved, could have been a bit faster though.",
]
CSAT_BAD_COMMENTS = [
    "Took a while to get this resolved.",
    "Still not sure the issue is fully fixed.",
    "Support was slow to respond on this one.",
    "Not happy with how long this took.",
    "We had to follow up multiple times before it got resolved.",
]

# CES: about the onboarding/setup effort, not story-dependent. Lower score is better (less effort).
CES_EASY_COMMENTS = [
    "Setup was quick and straightforward.",
    "Getting started was easier than we expected.",
    "No trouble at all setting things up.",
    "Smooth onboarding, nothing to complain about.",
    "We were up and running without any issues.",
]
CES_NEUTRAL_COMMENTS = [
    "Setup was okay, a few things took longer than expected.",
    "Not too hard, but not instant either.",
    "Took some effort but manageable.",
    "A bit of back and forth but we got there.",
    "Reasonable amount of effort to get going.",
]
CES_HARD_COMMENTS = [
    "Setup took a lot of effort.",
    "We needed a lot of help to get going.",
    "The onboarding process was harder than we expected.",
    "It took much longer than we hoped to get set up.",
    "We struggled quite a bit during setup.",
]


def _allowed_roles(customer_type: str, size: str, is_chain: bool) -> list:
    roles = list(CONTACT_ROLES_BY_TYPE[customer_type])
    if size == "large" or is_chain:
        roles.append(IT_MANAGER_ROLE)
    return roles


def _random_role(rng: np.random.Generator, roles: list, exclude: str | None = None) -> str:
    pool = [r for r in roles if r != exclude] or roles
    return rng.choice(pool)


def _random_daytime(rng: np.random.Generator, date) -> pd.Timestamp:
    """A realistic answer time: within ANSWER_HOUR_RANGE, never midnight."""
    base = pd.Timestamp(date).normalize()
    low_hour, high_hour = ANSWER_HOUR_RANGE
    seconds_of_day = int(rng.integers(low_hour * 3600, high_hour * 3600))
    return base + pd.Timedelta(seconds=seconds_of_day)


def _move_into_answer_window(rng: np.random.Generator, timestamp: pd.Timestamp) -> pd.Timestamp:
    """Keep the real timestamp if it is inside ANSWER_HOUR_RANGE; otherwise move it to the next morning, drawn in ANSWER_MORNING_HOUR_RANGE."""
    timestamp = timestamp.round("s")
    low_hour, high_hour = ANSWER_HOUR_RANGE
    day_start = timestamp.normalize()
    if timestamp < day_start + pd.Timedelta(hours=low_hour):
        morning_day = day_start  # too early: the coming morning is the same day
    elif timestamp >= day_start + pd.Timedelta(hours=high_hour):
        morning_day = day_start + pd.Timedelta(days=1)
    else:
        return timestamp
    morning_low, morning_high = ANSWER_MORNING_HOUR_RANGE
    seconds = int(rng.integers(morning_low * 3600, morning_high * 3600))
    return morning_day + pd.Timedelta(seconds=seconds)


def _draw_comment(rng: np.random.Generator, bucket: str, pool: list) -> str | None:
    share = COMMENT_SHARE_LOW_SCORE if bucket == "bad" else COMMENT_SHARE_DEFAULT
    if rng.random() >= share:
        return None
    return rng.choice(pool)


def _nps_bucket(score: int) -> str:
    if score >= NPS_PROMOTER_MIN:
        return "good"
    if score <= NPS_LOW_SCORE_MAX:
        return "bad"
    return "neutral"


def _nps_comment(
    rng: np.random.Generator, story: str, score: int, after_event: bool, customer_type: str, date: pd.Timestamp, low_engagement_decline_start
) -> str | None:
    bucket = _nps_bucket(score)
    default_good = [t.format(feature=rng.choice(FEATURE_NAMES_BY_TYPE[customer_type])) for t in NPS_DEFAULT_GOOD]

    if story == "champion_loss" and after_event:
        pool = {"bad": NPS_CHAMPION_LOSS_AFTER_DETRACTOR, "neutral": NPS_DEFAULT_NEUTRAL, "good": default_good}[bucket]
    elif story == "low_engagement" and low_engagement_decline_start is not None and date >= low_engagement_decline_start:
        pool = {"bad": NPS_LOW_ENGAGEMENT_DETRACTOR, "neutral": NPS_DEFAULT_NEUTRAL, "good": default_good}[bucket]
    elif story == "price_sensitive":
        pool = {"bad": NPS_PRICE_SENSITIVE_DETRACTOR, "neutral": NPS_PRICE_SENSITIVE_PASSIVE, "good": default_good}[bucket]
    elif story == "low_adoption":
        pool = {"bad": NPS_LOW_ADOPTION_DETRACTOR, "neutral": NPS_DEFAULT_NEUTRAL, "good": default_good}[bucket]
    else:
        # healthy, champion_loss before the event, low_engagement before its decline
        pool = {"bad": NPS_GENERIC_DETRACTOR, "neutral": NPS_DEFAULT_NEUTRAL, "good": default_good}[bucket]

    return _draw_comment(rng, bucket, pool)


def _csat_comment(rng: np.random.Generator, score: int) -> str | None:
    if score >= CSAT_GOOD_MIN:
        bucket, pool = "good", CSAT_GOOD_COMMENTS
    elif score <= CSAT_LOW_SCORE_MAX:
        bucket, pool = "bad", CSAT_BAD_COMMENTS
    else:
        bucket, pool = "neutral", CSAT_NEUTRAL_COMMENTS
    return _draw_comment(rng, bucket, pool)


def _ces_comment(rng: np.random.Generator, score: int) -> str | None:
    # lower score is better (less effort)
    if score <= CES_LOW_EFFORT_MAX:
        bucket, pool = "good", CES_EASY_COMMENTS
    elif score >= CES_HIGH_EFFORT_MIN:
        bucket, pool = "bad", CES_HARD_COMMENTS
    else:
        bucket, pool = "neutral", CES_NEUTRAL_COMMENTS
    return _draw_comment(rng, bucket, pool)


def _nps_score(rng: np.random.Generator, story: str, after_event: bool, date: pd.Timestamp, window_end: pd.Timestamp, low_engagement_decline_start) -> int:
    if story == "champion_loss" and after_event:
        low, high = NPS_CHAMPION_LOSS_AFTER_EVENT_RANGE
        return int(rng.integers(low, high + 1))
    if story == "low_engagement":
        before_low, before_high = NPS_LOW_ENGAGEMENT_RANGE_BEFORE
        after_low, after_high = NPS_LOW_ENGAGEMENT_RANGE_AFTER
        if low_engagement_decline_start is not None and date >= low_engagement_decline_start:
            total = (window_end - low_engagement_decline_start).total_seconds()
            progress = min(max((date - low_engagement_decline_start).total_seconds() / total, 0.0), 1.0) if total > 0 else 1.0
        else:
            progress = 0.0
        low = round(before_low - (before_low - after_low) * progress)
        high = round(before_high - (before_high - after_high) * progress)
        return int(rng.integers(low, high + 1))
    low, high = NPS_RANGE_BY_STORY[story]
    return int(rng.integers(low, high + 1))


def _nps_rows(
    rng: np.random.Generator, customer_id, customer_type, story, contact_role, roles, go_live_date, window_end, champion_loss_event_date, low_engagement_decline_start
) -> list[dict]:
    if go_live_date is None or pd.isna(go_live_date):
        return []

    rows = []
    date = pd.Timestamp(go_live_date) + relativedelta(months=NPS_FIRST_MONTHS_AFTER_GO_LIVE)
    while date <= window_end:
        after_event = story == "champion_loss" and champion_loss_event_date is not None and date >= champion_loss_event_date
        score = _nps_score(rng, story, after_event, date, window_end, low_engagement_decline_start)

        if after_event:
            role = _random_role(rng, roles, exclude=contact_role)
        elif rng.random() < NPS_RESPONDENT_IS_CONTACT_ROLE_SHARE:
            role = contact_role
        else:
            role = _random_role(rng, roles)

        comment = _nps_comment(rng, story, score, after_event, customer_type, date, low_engagement_decline_start)
        rows.append(
            {
                "customer_id": customer_id,
                "type": "NPS",
                "score": score,
                "comment": comment,
                "answered_at": _random_daytime(rng, date),
                "respondent_role": role,
                "ticket_id": None,
            }
        )
        date = date + relativedelta(months=NPS_INTERVAL_MONTHS)
    return rows


def _csat_rows(
    rng: np.random.Generator, customer_id, story, contact_role, roles, window_end, champion_loss_event_date, customer_tickets: pd.DataFrame
) -> list[dict]:
    rows = []
    resolved = customer_tickets[customer_tickets["resolved_at"].notna()]
    for _, ticket in resolved.iterrows():
        if rng.random() >= CSAT_SHARE_OF_RESOLVED_TICKETS:
            continue
        low, high = CSAT_RESPONSE_HOURS_RANGE
        candidate = ticket["resolved_at"] + pd.Timedelta(hours=rng.uniform(low, high))
        answered_at = _move_into_answer_window(rng, candidate)
        if answered_at.normalize() > pd.Timestamp(window_end).normalize():
            continue

        after_event = story == "champion_loss" and champion_loss_event_date is not None and ticket["created_at"] >= champion_loss_event_date
        if story == "champion_loss":
            score_low, score_high = CSAT_CHAMPION_LOSS_AFTER_EVENT_RANGE if after_event else CSAT_CHAMPION_LOSS_BEFORE_EVENT_RANGE
        else:
            score_low, score_high = CSAT_BASE_RANGE_BY_STORY[story]
        base = int(rng.integers(score_low, score_high + 1))
        score = min(5, base + 1) if ticket["resolved_first_contact"] else max(1, base - 1)

        role = _random_role(rng, roles, exclude=contact_role if after_event else None)
        comment = _csat_comment(rng, score)
        rows.append(
            {
                "customer_id": customer_id,
                "type": "CSAT",
                "score": score,
                "comment": comment,
                "answered_at": answered_at,
                "respondent_role": role,
                "ticket_id": ticket["ticket_id"],
            }
        )
    return rows


def _ces_rows(rng: np.random.Generator, customer_id, story, contact_role, go_live_date, window_end) -> list[dict]:
    if go_live_date is None or pd.isna(go_live_date):
        return []
    low, high = CES_WEEKS_AFTER_GO_LIVE_RANGE
    date = pd.Timestamp(go_live_date) + pd.Timedelta(weeks=int(rng.integers(low, high + 1)))
    if date > window_end:
        return []

    score_low, score_high = CES_RANGE_BY_STORY[story]
    score = int(rng.integers(score_low, score_high + 1))
    comment = _ces_comment(rng, score)

    return [
        {
            "customer_id": customer_id,
            "type": "CES",
            "score": score,
            "comment": comment,
            "answered_at": _random_daytime(rng, date),
            "respondent_role": contact_role,  # the person who did the onboarding
            "ticket_id": None,
        }
    ]


def generate_surveys(
    rng: np.random.Generator,
    customers_df: pd.DataFrame,
    internal_df: pd.DataFrame,
    onboarding_df: pd.DataFrame,
    signals_df: pd.DataFrame,
    tickets_df: pd.DataFrame,
) -> pd.DataFrame:
    """Generate the surveys table."""
    internal = internal_df.set_index("customer_id")
    customers = customers_df.set_index("customer_id")
    onboarding = onboarding_df.set_index("customer_id")
    signals = signals_df.set_index("customer_id")
    tickets_by_customer = tickets_df.groupby("customer_id")

    rows = []
    for customer_id in customers_df["customer_id"]:
        story = internal.loc[customer_id, "story"]
        size = internal.loc[customer_id, "size"]
        customer_type = customers.loc[customer_id, "type"]
        contact_role = customers.loc[customer_id, "contact_role"]
        is_chain = customers.loc[customer_id, "is_chain"]
        go_live_date = onboarding.loc[customer_id, "go_live_date"]
        window_end = signals.loc[customer_id, "window_end"]
        champion_loss_event_date = signals.loc[customer_id, "champion_loss_event_date"]
        low_engagement_decline_start = signals.loc[customer_id, "low_engagement_decline_start"]
        roles = _allowed_roles(customer_type, size, is_chain)

        rows.extend(
            _nps_rows(
                rng, customer_id, customer_type, story, contact_role, roles, go_live_date, window_end, champion_loss_event_date, low_engagement_decline_start
            )
        )

        customer_tickets = (
            tickets_by_customer.get_group(customer_id)
            if customer_id in tickets_by_customer.groups
            else pd.DataFrame(columns=["ticket_id", "created_at", "resolved_at", "resolved_first_contact"])
        )
        rows.extend(_csat_rows(rng, customer_id, story, contact_role, roles, window_end, champion_loss_event_date, customer_tickets))

        rows.extend(_ces_rows(rng, customer_id, story, contact_role, go_live_date, window_end))

    surveys_df = pd.DataFrame(rows).sort_values("answered_at").reset_index(drop=True)
    surveys_df.insert(0, "survey_id", range(1, len(surveys_df) + 1))
    surveys_df["ticket_id"] = surveys_df["ticket_id"].astype("Int64")
    return surveys_df[["survey_id", "customer_id", "type", "score", "comment", "answered_at", "respondent_role", "ticket_id"]]
