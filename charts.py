"""Chart specifications. Adding a chart means writing SQL, nothing else.

Each spec is data: a query, a renderer kind, and the column names that renderer
needs. `coverage` is SQL returning one row of (numerator, denominator); when the
share falls below the chart's THRESHOLDS tier it is replaced by a strip saying so,
which
is the difference between a chart that is missing and one that is quietly wrong.
"""
from typing import NamedTuple

# Start with tickets needing attention, then trends and commitments.
SECTIONS = ("Attention today", "Flow over time", "Commitments", "Retrospective",
            "Year in review")

# Optional-field charts are held to a lower bar than always-available ones: a
# field most tickets skip is still worth showing with a caveat, where an
# always-available one going quiet means something is wrong.
#
# 0.35 rather than the original 0.5 because of what the first live run measured:
# 195 of 517 closed tickets carry a real estimate, so at 0.5 the points charts
# hid themselves on the one project they were written for. Set deliberately just
# under that, which is the honest position: the number is a judgement about how
# little data is still worth plotting, not a property of the data. The caption
# carries the coverage figure either way, so a reader always sees what the chart
# is drawn from.
POINTS_TIER = 0.35
# 0.40, moved from 0.5 on 2026-08-21: carry_over measured 395 of 809 tickets on
# the live instance (49%) and was stripped. Partial sprint membership makes that
# chart understate carry-over rather than distort it, which is a floor on the
# number it reports and not a reason to withhold it. Before that, 0.5 rather than
# the original 0.7 on the same reasoning: the first live run put three affected
# charts at 60%, 64% and 52%, so 0.7 hid all three on data worth reading.
#
# Both moves were prompted by a chart being hidden, which is this number's
# standing failure mode: the honest question is whether a chart misleads at that
# coverage, not whether it is missing. Ask it in that order. Below about a third
# a strip stops being a judgement and becomes a way of never saying no, at which
# point the caption's coverage figure is doing all the work and the threshold may
# as well go.
DEFAULT_TIER = 0.40

# A chart names a TIER rather than carrying a number, so both knobs can be
# retuned in the report controls without editing code. Both values above were
# moved twice in one sitting by editing source, which is what prompted this.
#   threshold box: points=0.4, then Save as default
# Saved values are remembered in sync_state, the same way the sync scope is.
# ponytail: two tiers, no per-chart override. Upgrade path when one chart
# genuinely needs its own number is to accept a chart key here as a third kind
# of name; nothing else has to change.
THRESHOLDS = {"default": DEFAULT_TIER, "points": POINTS_TIER}

# How far back the time series charts look. Long enough to show a trend, short
# enough that the x-axis stays readable and the report stops growing.
WINDOW_WEEKS = 26

# Charts that deliberately ignore the report's since, and why. A dict rather than a
# comment because the report header reads it: a page claiming every chart covers
# a window while one does not is worse than no claim at all.
WINDOW_EXEMPT = {
    "active_sprint_scope": "scope at the mirrored snapshot, regardless of sprint start date",
    "active_sprint_tickets": "tickets supporting the active sprint snapshot",
    "aging_wip": "always current, so the window would hide the oldest work it exists to find",
    "carried_sprints": "a carried ticket is old by definition, so a window hides the worst of them",
    "issue_classification": "all scoped tickets, including older open work excluded from totals",
    "epic_history_coverage": "current relationship gaps; dated event coverage follows the window",
}


class Chart(NamedTuple):
    key: str
    section: str
    title: str
    kind: str
    sql: str
    caption: str
    # Shared across instances, which is safe only because nothing mutates it.
    # A NamedTuple field cannot be rebound, but the dict itself is still shared;
    # treat it as read-only.
    options: dict = {}
    coverage: str | None = None
    tier: str = "default"   # a key of THRESHOLDS, not a number


# Both active snapshots and closed-sprint outcomes use the same membership rules.
# Each windows row supplies start, finish and whether finish itself is included.
SPRINT_MEMBERSHIP_SQL = """
            sprint_changes AS (
                SELECT key, ts, history_id,
                       str_split(coalesce(from_id, ''), ', ') AS from_ids,
                       str_split(coalesce(to_id, ''), ', ') AS to_ids
                FROM changes WHERE field = 'Sprint'
            ),
            candidates AS (
                SELECT w.sprint_id, c.key
                FROM windows w JOIN sprint_changes c
                  ON list_contains(c.to_ids, CAST(w.sprint_id AS VARCHAR))
                  OR list_contains(c.from_ids, CAST(w.sprint_id AS VARCHAR))
                UNION
                SELECT sprint_id, key FROM issue_sprints
            ),
            membership AS (
                SELECT w.*, sc.key, i.is_subtask, i.created, i.summary,
                       -- Classify each scoped ticket once at the chosen start.
                       coalesce(
                           (SELECT list_contains(c.to_ids, CAST(w.sprint_id AS VARCHAR))
                            FROM sprint_changes c
                            WHERE c.key = sc.key AND c.ts <= w.start
                            ORDER BY c.ts DESC, c.history_id DESC LIMIT 1),
                           CASE
                             WHEN i.created > w.start THEN FALSE
                             WHEN NOT EXISTS (SELECT 1 FROM sprint_changes c WHERE c.key = sc.key)
                               THEN i.created <= w.start AND EXISTS (
                                   SELECT 1 FROM issue_sprints m
                                   WHERE m.key = sc.key AND m.sprint_id = w.sprint_id)
                             WHEN NOT (
                                 SELECT list_contains(c.from_ids, CAST(w.sprint_id AS VARCHAR))
                                 FROM sprint_changes c WHERE c.key = sc.key
                                 ORDER BY c.ts, c.history_id LIMIT 1)
                               THEN FALSE
                             -- First observed already in the sprint: preserve
                             -- uncertainty instead of treating a return as new work.
                           END
                       ) AS committed,
                       coalesce(
                           (SELECT list_contains(c.to_ids, CAST(w.sprint_id AS VARCHAR))
                            FROM sprint_changes c
                            WHERE c.key = sc.key
                              AND (c.ts < w.finish OR (w.inclusive_finish AND c.ts = w.finish))
                            ORDER BY c.ts DESC, c.history_id DESC LIMIT 1),
                           -- With no earlier change, the first change's prior
                           -- membership also describes the state at the cutoff.
                           (SELECT list_contains(c.from_ids, CAST(w.sprint_id AS VARCHAR))
                            FROM sprint_changes c WHERE c.key = sc.key
                            ORDER BY c.ts, c.history_id LIMIT 1),
                           EXISTS (
                               SELECT 1 FROM issue_sprints m
                               WHERE m.key = sc.key AND m.sprint_id = w.sprint_id)
                       ) AS retained,
                       (
                           EXISTS (
                               SELECT 1 FROM sprint_changes c
                               WHERE c.key = sc.key AND c.ts > w.start
                                 AND (c.ts < w.finish OR (w.inclusive_finish AND c.ts = w.finish))
                                 AND list_contains(c.to_ids, CAST(w.sprint_id AS VARCHAR))
                                 AND NOT list_contains(c.from_ids, CAST(w.sprint_id AS VARCHAR))
                           ) OR (
                               i.created > w.start AND (i.created < w.finish
                                   OR (w.inclusive_finish AND i.created = w.finish))
                               -- Assignment at creation is not a changelog event.
                               -- Later changes preserve its evidence in from_ids.
                               AND coalesce(
                                   (SELECT list_contains(c.from_ids, CAST(w.sprint_id AS VARCHAR))
                                    FROM sprint_changes c WHERE c.key = sc.key
                                    ORDER BY c.ts, c.history_id LIMIT 1),
                                   EXISTS (SELECT 1 FROM issue_sprints m
                                           WHERE m.key = sc.key AND m.sprint_id = w.sprint_id)
                               )
                           )
                       ) AS added
                FROM windows w
                JOIN candidates sc ON sc.sprint_id = w.sprint_id
                JOIN issues i ON i.key = sc.key
            )
"""

ACTIVE_SPRINT_SQL = """
    WITH freshest AS (
        SELECT * FROM issue_sprints_all
        QUALIFY dense_rank() OVER (
            PARTITION BY sprint_id ORDER BY fetched_at DESC NULLS LAST
        ) = 1
    ),
    windows AS (
        SELECT sprint_id, max(sprint_name) AS sprint_name, min(start) AS start,
               snapshot.finish, TRUE AS inclusive_finish
        FROM freshest
        CROSS JOIN (
            SELECT try_cast(derived_sync_at AS TIMESTAMPTZ) AT TIME ZONE 'UTC' AS finish
            FROM sync_state
        ) snapshot
        GROUP BY sprint_id, snapshot.finish
        -- Equally fresh snapshots must agree on activity and the start boundary.
        HAVING bool_and(coalesce(state, '') = 'active')
           AND count(start) = count(*) AND count(DISTINCT start) = 1
           AND min(start) <= snapshot.finish
    ),
""" + SPRINT_MEMBERSHIP_SQL + """,
    classified AS (
        SELECT *,
               coalesce(sprint_name, 'Unnamed sprint') || ' (#' || sprint_id || ')' AS sprint,
               CASE WHEN is_subtask = FALSE THEN 'Main work'
                    WHEN is_subtask THEN 'Subtasks' ELSE 'Unknown type' END AS work,
               CASE WHEN committed THEN 'Original'
                    WHEN committed IS NULL THEN 'Unknown' ELSE 'Added' END AS origin
        FROM membership
        WHERE (committed OR added OR committed IS NULL)
          AND (created IS NULL OR created <= finish)
    )
"""

ACTIVE_SPRINT_CHARTS = ("active_sprint_scope", "active_sprint_tickets")
EPIC_SCOPE_CHARTS = ("epic_scope_trend", "epic_scope_by_week", "epic_history_coverage")

EPIC_EVENTS_SQL = """
    WITH events AS (
        SELECT * FROM epic_events
        WHERE is_subtask = FALSE AND (
            kind = 'history_gap' OR ts IS NULL OR (
                in_window(ts) AND ts <= (
                    SELECT try_cast(derived_sync_at AS TIMESTAMPTZ) AT TIME ZONE 'UTC'
                    FROM sync_state
                )
            )
        )
    )
"""
EPIC_COVERAGE_SQL = EPIC_EVENTS_SQL + """
    SELECT count(*) FILTER (WHERE reason IN ('Epic', 'No epic at event', 'Non-epic parent')
                                  AND ts IS NOT NULL), count(*)
    FROM events WHERE kind <> 'history_gap'
"""

CHARTS = [
    Chart(
        key="active_sprint_scope",
        section="Commitments",
        title="Active sprint scope",
        kind="table",
        caption="Distinct tickets per active sprint in the mirrored data. Original means "
                "in the sprint at its start; added means first joined after the start. "
                "Removed means absent at the snapshot, including later-removed additions, "
                "so these columns overlap. Returning tickets keep their origin and are no "
                "longer removed. Unknown means initial membership cannot be established. "
                "Main work, subtasks and unknown issue types are separate. "
                "Ignores the since window. "
                "Sprint state and start use the freshest mirrored evidence. Equally fresh "
                "snapshots must agree on activity and a known start date.",
        options={"headers": ["sprint", "work", "original", "added", "removed", "unknown"],
                 "sortable": True},
        sql=ACTIVE_SPRINT_SQL + """
            SELECT sprint, work,
                   count(*) FILTER (WHERE origin = 'Original') AS original,
                   count(*) FILTER (WHERE origin = 'Added') AS added,
                   count(*) FILTER (WHERE NOT retained) AS removed,
                   count(*) FILTER (WHERE origin = 'Unknown') AS unknown
            FROM classified
            GROUP BY sprint_id, sprint, start, work
            ORDER BY start DESC, sprint_id, work
        """,
    ),
    Chart(
        key="active_sprint_tickets",
        section="Commitments",
        title="Active sprint tickets",
        kind="table",
        caption="Every ticket supporting the active sprint counts, including removed work. "
                "Membership includes changes at the snapshot time. A return with uncertain "
                "initial membership remains unknown, never a confirmed addition. "
                "All rows respect the report's component and epic filters; "
                "ignores the since window. "
                "Sprints without any remaining metadata in the mirror cannot appear.",
        options={"headers": ["sprint", "key", "summary", "work", "origin", "membership"],
                 "sortable": True, "links": ["key"]},
        sql=ACTIVE_SPRINT_SQL + """
            SELECT sprint, key, summary, work, origin,
                   CASE WHEN retained THEN 'In sprint' ELSE 'Removed' END AS membership
            FROM classified
            ORDER BY start DESC, sprint_id, work, origin, key
        """,
    ),
    Chart(
        key="sprint_scope_changes",
        section="Commitments",
        title="Sprint scope changes",
        kind="hbars",
        caption="Confirmed non-subtask counts just before actual closure, for closed sprints. "
                "Subtask completions and unknown issue classifications are separate series. "
                "Sprints missing a close time are labelled scheduled end fallback. "
                "Original work is split into delivered, unfinished, removed and dropped. "
                "Added counts work first added after the start, including later removals; "
                "added_delivered is the subset still in the sprint and done at its end. "
                "Unknown counts uncertain start membership or unknown end status; "
                "subtasks_unknown reports the same uncertainty among confirmed subtasks. "
                "known additions with unknown outcomes still count as added. "
                "Dropped work is not delivery; sprints absent from the mirror cannot be shown. "
                "Conflicting snapshots use the earliest start and latest close time "
                "(latest scheduled end when no close time is available).",
        options={"labels": "sprint", "series": [
            "original_delivered", "original_unfinished", "original_removed",
            "original_dropped", "added", "added_delivered", "unknown",
            "original_subtasks_completed", "added_subtasks_completed", "subtasks_unknown",
            "classification_unknown",
        ]},
        sql="""
            WITH windows AS (
                SELECT sprint_id, max(sprint_name) AS sprint_name,
                       min(start) AS start,
                       coalesce(max(completed_at), max("end")) AS finish,
                       max(completed_at) IS NULL AS scheduled_fallback,
                       FALSE AS inclusive_finish
                -- Dates belong to the sprint, even when the selected team's
                -- tickets were all removed and only another team retains it.
                FROM issue_sprints_all
                GROUP BY sprint_id
                -- Freshest state wins; conflicting ties do not establish closure.
                HAVING first(coalesce(state, '') ORDER BY fetched_at DESC NULLS LAST,
                             coalesce(state, '') = 'closed', key, ordinal) = 'closed'
                   AND min(start) IS NOT NULL
                   AND in_window(min(start))
                   AND coalesce(max(completed_at), max("end")) <= now() AT TIME ZONE 'UTC'
            ),
        """ + SPRINT_MEMBERSHIP_SQL + """,
            outcomes AS (
                SELECT m.*, CASE WHEN s.category IN ('new', 'indeterminate', 'done')
                                 THEN s.category = 'done' END AS done,
                       d.status IN (SELECT status FROM abandoned_status) AS dropped
                FROM membership m
                LEFT JOIN status_durations d
                  ON d.key = m.key AND d.entered < m.finish AND d.left_at >= m.finish
                LEFT JOIN statuses s ON s.name = d.status
                WHERE m.committed OR m.added OR m.committed IS NULL
            )
            SELECT CASE WHEN scheduled_fallback THEN '[scheduled end fallback] '
                        ELSE '' END || sprint_name AS sprint,
                   count(*) FILTER (WHERE is_subtask = FALSE AND committed AND retained AND done
                                    AND NOT dropped) AS original_delivered,
                   count(*) FILTER (WHERE is_subtask = FALSE AND committed
                                    AND retained AND NOT done)
                       AS original_unfinished,
                   count(*) FILTER (WHERE is_subtask = FALSE AND committed AND NOT retained)
                       AS original_removed,
                   count(*) FILTER (WHERE is_subtask = FALSE AND committed
                                    AND retained AND done AND dropped)
                       AS original_dropped,
                   count(*) FILTER (WHERE is_subtask = FALSE AND added AND NOT committed) AS added,
                   count(*) FILTER (WHERE is_subtask = FALSE AND added AND NOT committed
                                    AND retained AND done
                                    AND NOT dropped)
                       AS added_delivered,
                   count(*) FILTER (WHERE is_subtask = FALSE AND
                                    (committed IS NULL OR (retained AND done IS NULL))) AS unknown,
                   count(*) FILTER (WHERE is_subtask AND committed AND retained AND done
                                    AND NOT dropped) AS original_subtasks_completed,
                   count(*) FILTER (WHERE is_subtask AND added AND NOT committed
                                    AND retained AND done AND NOT dropped)
                       AS added_subtasks_completed,
                   count(*) FILTER (WHERE is_subtask AND
                                    (committed IS NULL OR (retained AND done IS NULL)))
                       AS subtasks_unknown,
                   count(*) FILTER (WHERE is_subtask IS NULL) AS classification_unknown
            FROM outcomes
            GROUP BY sprint_id, sprint_name, start, scheduled_fallback
            ORDER BY start DESC, sprint_id
        """,
    ),
    Chart(
        key="aging_wip",
        section="Attention today",
        title="Active / available: aging work",
        kind="table",
        caption="Open tickets by days in their current status. The chart that "
                "changes what you do today. Ignores the since window: a window drops any "
                "ticket created before it, which is exactly the oldest work here.",
        options={"headers": ["key", "summary", "status", "assignee", "days"],
                 "shade": "days", "sortable": True, "links": ["key"]},
        sql="""
            SELECT i.key,
                   -- Truncated in SQL rather than styled in CSS: the table
                   -- renderer has no per-cell tooltip to hold the rest, and the
                   -- key beside it is a link to the whole ticket.
                   CASE WHEN length(i.summary) > 60
                        THEN left(i.summary, 59) || '…' ELSE i.summary END AS summary,
                   i.status,
                   COALESCE(p.display_name, 'Unassigned') AS assignee,
                   date_diff('day', d.entered, now()) AS days
            FROM issues i
            LEFT JOIN people p ON p.account_id = i.assignee_id
            JOIN (SELECT key, max(entered) AS entered FROM status_durations GROUP BY key) d
                 ON d.key = i.key
            WHERE attention_group(i.status, i.status_category) = 'active'
            -- key last, so the order is total. 43 day-values are shared here and
            -- five tickets sit on the cutoff, so without it the fortieth row was
            -- whichever of them the scan happened to reach first.
            ORDER BY days DESC, i.key
            LIMIT 40
        """,
    ),
    Chart(
        key="created_vs_closed",
        section="Flow over time",
        title="Created versus closed per week",
        kind="lines",
        caption="Created counts confirmed non-subtasks; delivered and dropped count closures. "
                "Reclosed tickets count again. Subtask completions are separate closure events. "
                "Dropped work is counted separately: it is a real outcome, and "
                "it is not delivery.",
        # Interactive: ~100 weekly points across three series, where reading an
        # exact value off a 480px axis is guesswork.
        options={"x": "week", "series": ["created", "delivered", "dropped", "subtasks_completed"],
                 "interactive": True},
        sql="""
            WITH c AS (
                SELECT date_trunc('week', created) AS week, count(*) AS created
                FROM issues WHERE is_subtask = FALSE AND in_window(created) GROUP BY 1
            ),
            d AS (
                SELECT date_trunc('week', ts) AS week,
                       count(*) FILTER (WHERE i.is_subtask = FALSE AND NOT c.abandoned)
                           AS delivered,
                       count(*) FILTER (WHERE i.is_subtask = FALSE AND c.abandoned) AS dropped,
                       count(*) FILTER (WHERE i.is_subtask AND NOT c.abandoned)
                           AS subtasks_completed
                FROM closures c JOIN issues i ON i.key = c.key WHERE in_window(ts) GROUP BY 1
            )
            -- ::DATE because date_trunc returns a TIMESTAMP, and the axis label is
            -- the value's own str(): a weekly chart was printing '2026-01-05 00:00:00',
            -- nineteen characters of which the last eight are always midnight.
            SELECT COALESCE(c.week, d.week)::DATE AS week,
                   COALESCE(c.created, 0) AS created,
                   COALESCE(d.delivered, 0) AS delivered,
                   COALESCE(d.dropped, 0) AS dropped,
                   COALESCE(d.subtasks_completed, 0) AS subtasks_completed
            FROM c FULL OUTER JOIN d ON c.week = d.week
            ORDER BY week
        """,
    ),
    Chart(
        key="flow_trend",
        section="Flow over time",
        title="New versus done, four week trend",
        kind="combo",
        caption="Confirmed non-subtask creation and closure events, smoothed over four weeks. "
                "Subtask completion events are shown separately. Reclosed tickets count again. "
                "Week to week noise hides the direction; this is the direction. "
                "The bars are the answer the three lines only imply: arriving minus "
                "everything that leaves, delivered and dropped both. Above zero the "
                "backlog grew that week. Same axis, because they are the same unit "
                "and the bars are literally the difference between the lines.",
        options={"x": "week",
                 "series": ["net_trend", "new_trend", "done_trend", "dropped_trend",
                            "subtasks_completed_trend"],
                 "bars": ["net_trend"], "interactive": True},
        # The week series is generated rather than taken from the data, so a week
        # in which nothing happened is a zero rather than a missing row. Without
        # that a four-week mean averages four arbitrary weeks instead of four
        # calendar ones, and reads a quiet period as steady output.
        #
        # The mean is computed over every week and the window is applied after,
        # so the first weeks shown average the weeks genuinely before them. Filter
        # first and the mean restarts at the window edge, drawing a ramp out of
        # nothing.
        sql="""
            WITH weeks AS (
                SELECT unnest(generate_series(
                    (SELECT min(date_trunc('week', created)) FROM issues),
                    -- Closures can occur after the last creation, including
                    -- subtask completions with no new main delivery tickets.
                    (SELECT greatest(max(date_trunc('week', created)),
                            (SELECT max(date_trunc('week', ts)) FROM closures)) FROM issues),
                    INTERVAL 1 WEEK))::DATE AS week
            ),
            c AS (SELECT date_trunc('week', created)::DATE w, count(*) n
                  FROM issues WHERE is_subtask = FALSE GROUP BY 1),
            d AS (SELECT date_trunc('week', ts)::DATE w, count(*) n
                  FROM closures c JOIN issues i ON i.key = c.key
                  WHERE i.is_subtask = FALSE AND NOT c.abandoned GROUP BY 1),
            -- Dropped work leaves the backlog exactly as delivered work does.
            -- Omitting it made the gap between the two lines read as backlog
            -- growth of 271 over 26 weeks where the backlog chart showed 121.
            x AS (SELECT date_trunc('week', ts)::DATE w, count(*) n
                  FROM closures c JOIN issues i ON i.key = c.key
                  WHERE i.is_subtask = FALSE AND c.abandoned GROUP BY 1),
            sub AS (SELECT date_trunc('week', ts)::DATE w, count(*) n
                    FROM closures c JOIN issues i ON i.key = c.key
                    WHERE i.is_subtask AND NOT c.abandoned GROUP BY 1),
            trend AS (
                SELECT weeks.week,
                       round(avg(COALESCE(c.n, 0)) OVER (
                           ORDER BY weeks.week ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
                       ), 1) AS new_trend,
                       round(avg(COALESCE(d.n, 0)) OVER (
                           ORDER BY weeks.week ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
                       ), 1) AS done_trend,
                       round(avg(COALESCE(x.n, 0)) OVER (
                           ORDER BY weeks.week ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
                       ), 1) AS dropped_trend,
                       round(avg(COALESCE(sub.n, 0)) OVER (
                           ORDER BY weeks.week ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
                       ), 1) AS subtasks_completed_trend
                FROM weeks
                LEFT JOIN c ON c.w = weeks.week
                LEFT JOIN d ON d.w = weeks.week
                LEFT JOIN x ON x.w = weeks.week
                LEFT JOIN sub ON sub.w = weeks.week
            )
            SELECT week, new_trend, done_trend, dropped_trend, subtasks_completed_trend,
                   -- Rounded after subtracting, not a sum of rounded means: the
                   -- three lines are each rounded for display and their rounding
                   -- errors would otherwise land in the bar.
                   round(new_trend - done_trend - dropped_trend, 1) AS net_trend
            FROM trend
            WHERE in_window(week)
            ORDER BY week
        """,
    ),
    Chart(
        key="flow_per_sprint",
        section="Commitments",
        title="New, delivered and dropped per sprint",
        kind="hbars",
        caption="Confirmed non-subtask arrivals and closures, with subtask completions separate. "
                "Reclosed tickets count again. Each mutation belongs to the sprint running "
                "when it happened, rather than to a calendar week. Sprints vary "
                "from three to twenty days here, so read these as totals for a "
                "sprint and not as rates.",
        options={"labels": "sprint",
                 "series": ["arrived", "delivered", "dropped", "subtasks_completed"],
                 # Coverage counts mutations here, not tickets: "of 22347 tickets"
                 # would be a false sentence about a project with 1151 of them.
                 "unit": "mutations"},
        # Sprint totals, not per-day rates: the lengths genuinely differ, and
        # dividing would invent a precision the sprint boundaries do not have.
        sql="""
            SELECT ms.sprint_name AS sprint,
                   count(*) FILTER (WHERE i.is_subtask = FALSE AND ms.kind = 'created') AS arrived,
                   count(*) FILTER (WHERE i.is_subtask = FALSE AND c.key IS NOT NULL
                                    AND NOT c.abandoned) AS delivered,
                   count(*) FILTER (WHERE i.is_subtask = FALSE AND c.key IS NOT NULL
                                    AND c.abandoned) AS dropped,
                   count(*) FILTER (WHERE i.is_subtask AND c.key IS NOT NULL
                                    AND NOT c.abandoned) AS subtasks_completed
            FROM mutation_sprint ms
            JOIN issues i ON i.key = ms.key
            LEFT JOIN closures c
                   ON c.key = ms.key AND c.ts = ms.ts AND ms.kind = 'status'
            WHERE in_window(ms.ts)
            GROUP BY 1, ms.sprint_start
            ORDER BY ms.sprint_start DESC
        """,
        # Both displayed classifications contribute to coverage, so a subtask-only
        # component is not suppressed by an empty main-ticket denominator.
        coverage="""
            SELECT (SELECT count(*) FROM mutation_sprint m JOIN issues i ON i.key = m.key
                    WHERE i.is_subtask IS NOT NULL AND in_window(ts)),
                   (SELECT count(*) FROM mutations m JOIN issues i ON i.key = m.key
                    WHERE i.is_subtask IS NOT NULL AND in_window(ts))
        """,
    ),
    Chart(
        key="cfd",
        section="Flow over time",
        title="Cumulative flow",
        kind="stacked",
        caption="Confirmed non-subtasks per status, sampled weekly. A widening band is a queue.",
        # Interactive: 26 weekly snapshots across 9 bands, where reading one
        # band off a stacked SVG means measuring the gap by eye.
        options={"x": "day", "band": "status", "value": "tickets", "interactive": True},
        # One snapshot day per week, NOT date_trunc + count(*) over the week: that
        # sums seven days of counts and inflates every value about sevenfold while
        # leaving the shape intact, so the error is invisible in the picture. Daily
        # bars were the plan's version and produced 222 bars 1px wide in a 78KB SVG.
        sql=f"""
            WITH horizon AS (
                -- Spans close at the moment derive ran, so a series running to
                -- current_date ends after the data does. The inner join then
                -- drops that snapshot rather than showing it as zero, and the
                -- chart stops early with nothing to say it has.
                SELECT least(current_date, max(left_at)::DATE) AS d FROM status_durations
            ),
            days AS (
                SELECT unnest(generate_series(
                    greatest((SELECT min(created)::DATE FROM issues),
                             (SELECT d FROM horizon) - INTERVAL {WINDOW_WEEKS} WEEK),
                    (SELECT d FROM horizon), INTERVAL 1 DAY))::DATE AS day
            ),
            snapshots AS (SELECT max(day) AS day FROM days
                          WHERE in_window(day) GROUP BY date_trunc('week', day))
            SELECT s.day, d.status, count(*) AS tickets
            FROM snapshots s
            JOIN status_durations d
              -- left_at, not left_at::DATE: truncating excludes the final day,
              -- because midnight on that date is not less than the date itself.
              ON s.day >= d.entered::DATE AND s.day < d.left_at
            JOIN issues i ON i.key = d.key AND i.is_subtask = FALSE
            GROUP BY 1, 2
            ORDER BY 1, 2
        """,
    ),
    Chart(
        key="net_open",
        section="Flow over time",
        title="Open tickets over time",
        kind="lines",
        caption="Open confirmed non-subtasks. Counted from the "
                "status history rather than created minus closed, because a "
                "reopened ticket closes twice and that arithmetic double counts it.",
        options={"x": "day", "series": ["open_tickets"], "interactive": True},
        sql=f"""
            WITH horizon AS (
                SELECT least(current_date, max(left_at)::DATE) AS d FROM status_durations
            ),
            days AS (
                SELECT unnest(generate_series(
                    greatest((SELECT min(created)::DATE FROM issues),
                             (SELECT d FROM horizon) - INTERVAL {WINDOW_WEEKS} WEEK),
                    (SELECT d FROM horizon), INTERVAL 1 DAY))::DATE AS day
            ),
            snapshots AS (SELECT max(day) AS day FROM days
                          WHERE in_window(day) GROUP BY date_trunc('week', day))
            SELECT s.day,
                   count(DISTINCT d.key) FILTER (WHERE st.category <> 'done') AS open_tickets
            FROM snapshots s
            JOIN status_durations d ON s.day >= d.entered::DATE AND s.day < d.left_at
            JOIN statuses st ON st.name = d.status
            JOIN issues i ON i.key = d.key AND i.is_subtask = FALSE
            GROUP BY 1
            ORDER BY 1
        """,
    ),
    Chart(
        key="cycle_scatter",
        section="Flow over time",
        title="Cycle time",
        kind="scatter",
        caption="One point per closed ticket. The median and 85th percentile "
                "describe past delivery times, not promises about future work.",
        # 309 points on the real project. Zoom and per-point readout are the
        # difference between a cloud and a chart you can interrogate.
        options={"x": "resolved", "y": "cycle_days", "interactive": True, "guides_sql": """
            SELECT quantile_cont(cycle_days, 0.5), quantile_cont(cycle_days, 0.85)
            FROM cycle_times
        """},
        sql="SELECT resolved, cycle_days FROM cycle_times "
            "WHERE in_window(resolved) ORDER BY resolved",
        coverage="""
            SELECT (SELECT count(*) FROM cycle_times WHERE in_window(resolved)),
                   (SELECT count(*) FROM issues
                    WHERE resolved IS NOT NULL AND in_window(resolved))
        """,
    ),
    Chart(
        key="time_in_status",
        section="Retrospective",
        title="Median days in status, by issue type",
        kind="matrix",
        caption="Where the weeks actually go. Review queues show up here first.",
        # A matrix, not grouped bars: the type names are data, so a bar chart
        # would need a pivot with dynamic columns. Shading a table costs nothing
        # and reuses a renderer that already exists.
        # `tickets` is not decoration: flows skip statuses, so each row is a median
        # over a different population. On the first real project one status held
        # 1145 tickets and another held 1, and shaded by days alone the two rows
        # looked equally authoritative. Shading stays on days; the count is there
        # to say how much weight the number can carry.
        options={"headers": ["type", "status", "days", "tickets"], "shade": "days",
                 "sortable": True},
        # Done-category statuses are excluded because status_durations closes an
        # open span at now(): a closed ticket's Done span measures time since
        # resolution, which read 207 days in the fixtures and swamped the real
        # queues. An open ticket's current span still ends at now(), and that one
        # is exactly what this chart should measure.
        sql="""
            SELECT i.type, d.status,
                   quantile_cont(date_diff('minute', d.entered, d.left_at) / 1440.0, 0.5) AS days,
                   count(DISTINCT d.key) AS tickets
            FROM status_durations d
            JOIN issues i ON i.key = d.key
            JOIN statuses s ON s.name = d.status
            WHERE s.category <> 'done' AND in_window(d.entered)
            GROUP BY 1, 2
            HAVING count(*) >= 1
            ORDER BY 1, 2
        """,
    ),
    Chart(
        key="per_fix_version",
        section="Commitments",
        title="Delivered versus open, per version",
        kind="hbars",
        caption="Distinct confirmed non-subtasks per version, with completed subtasks separate. "
                "A ticket tagged with multiple versions counts once in each.",
        options={"labels": "fix_version",
                 "series": ["delivered", "dropped", "open", "subtasks_completed"]},
        # UNNEST, so a ticket tagged with two versions counts in both rather than
        # being dropped or arbitrarily attributed to one.
        sql="""
            SELECT v AS fix_version,
                   count(*) FILTER (WHERE is_subtask = FALSE AND status_category = 'done'
                                    AND NOT abandoned)
                       AS delivered,
                   count(*) FILTER (WHERE is_subtask = FALSE AND abandoned) AS dropped,
                   count(*) FILTER (WHERE is_subtask = FALSE AND status_category <> 'done') AS open,
                   count(*) FILTER (WHERE is_subtask AND status_category = 'done'
                                    AND NOT abandoned) AS subtasks_completed
            FROM issues i, UNNEST(i.fix_versions) AS t(v)
            WHERE (in_window(i.created) OR in_window(i.resolved))
            GROUP BY 1
            ORDER BY 1
        """,
    ),
    Chart(
        key="per_epic",
        section="Commitments",
        title="Progress per epic",
        kind="hbars",
        caption="Distinct confirmed non-subtasks only; subtasks are not rolled up to epics. "
                "Delivered, dropped, open and percent done use that same population. "
                "The 40 largest by ticket count, biggest first. Horizontal because "
                "the label is a key and a title, which a vertical axis gives three "
                "characters: all 138 epics laid out this way would be 9108px tall, "
                "so the tail is not shown. Hover a bar for the full title. Parents "
                "outside the scope of this report appear by key alone, which is "
                "about a third of them.",
        # Horizontal, and capped at 40. Vertical bars gave each label three
        # characters; zoom made the bars readable but never the names. Horizontal
        # gives every label a line, at the cost of 66px per epic, so all 138 would
        # be 9108px. 40 covers 68% of tickets and 29 of the 138 hold one ticket
        # each. Not upgraded by uPlot: every value is printed at its bar end and
        # every name is written out, so there is nothing for zoom to reveal.
        # delivered/dropped/open stay disjoint and sum to the total.
        options={"labels": "epic", "series": ["delivered", "dropped", "open"]},
        sql="""
            SELECT CASE WHEN e.summary IS NULL THEN i.parent
                        ELSE i.parent || '  ' || e.summary END AS epic,
                   count(*) FILTER (WHERE i.status_category = 'done' AND NOT i.abandoned)
                       AS delivered,
                   count(*) FILTER (WHERE i.abandoned) AS dropped,
                   count(*) FILTER (WHERE i.status_category <> 'done') AS open,
                   round(100.0 * count(*) FILTER (WHERE i.status_category = 'done'
                                                    AND NOT i.abandoned) / count(*)) AS percent_done
            FROM issues i
            -- The parent is routinely outside the fetched scope, so this is a LEFT
            -- JOIN and the label falls back to the bare key rather than half a one.
            LEFT JOIN issues e ON e.key = i.parent
            WHERE i.is_subtask = FALSE AND i.parent IS NOT NULL
              AND (in_window(i.created) OR in_window(i.resolved))
            GROUP BY 1
            -- Ordered before limiting, so the cap keeps the epics worth keeping.
            -- Tie-broken on the label, which GROUP BY 1 makes unique, so the order
            -- is total: on count alone, epics with equal totals came back in an
            -- arbitrary order and two renders of one database did not diff.
            ORDER BY count(*) DESC, 1
            LIMIT 40
        """,
    ),
    Chart(
        key="epic_scope_trend",
        section="Commitments",
        title="Epic scope and completions per week",
        kind="lines",
        caption="Confirmed non-subtask events under known epic parents. Additions and removals "
                "count recorded parent changes; completion does not remove scope. Returns and "
                "reclosures count again. Dropped work is separate from delivery. Counts are "
                "observed history, not a reconstructed opening scope or backlog. Missing "
                "parent history can understate them; see Epic history coverage. Quiet weeks "
                "are zero observed events, not proof of complete history.",
        options={"x": "week", "series": ["added", "removed", "delivered", "dropped"],
                 "interactive": True, "unit": "events with known parentage"},
        coverage=EPIC_COVERAGE_SQL,
        sql=EPIC_EVENTS_SQL + """,
            weeks AS (
                SELECT unnest(generate_series(date_trunc('week', min(ts)),
                              date_trunc('week', max(ts)), INTERVAL 1 WEEK))::DATE AS week
                FROM events WHERE kind <> 'history_gap'
            ),
            counts AS (
                SELECT date_trunc('week', ts)::DATE AS week,
                       count(*) FILTER (WHERE kind = 'added') AS added,
                       count(*) FILTER (WHERE kind = 'removed') AS removed,
                       count(*) FILTER (WHERE kind = 'delivered') AS delivered,
                       count(*) FILTER (WHERE kind = 'dropped') AS dropped
                FROM events WHERE reason = 'Epic' AND ts IS NOT NULL GROUP BY 1
            )
            SELECT week, coalesce(added, 0) AS added, coalesce(removed, 0) AS removed,
                   coalesce(delivered, 0) AS delivered, coalesce(dropped, 0) AS dropped
            FROM weeks LEFT JOIN counts USING (week) ORDER BY week
        """,
    ),
    Chart(
        key="epic_scope_by_week",
        section="Commitments",
        title="Epic scope by week",
        kind="table",
        caption="The same confirmed events, by epic and week. Net scope is added minus removed; "
                "delivery and dropped outcomes do not change membership. Parentage is evaluated "
                "at each event, using the resulting parent for a simultaneous status/parent edit. "
                "Current parent alone never supplies historical membership. Issue classification "
                "and parent hierarchy use mirrored metadata. Subtasks are excluded. No rows "
                "are truncated; report component and excluded-epic filters apply.",
        options={"headers": ["week", "epic", "summary", "added", "removed", "net_scope",
                             "delivered", "dropped"], "sortable": True, "links": ["epic"],
                 "unit": "events with known parentage"},
        coverage=EPIC_COVERAGE_SQL,
        sql=EPIC_EVENTS_SQL + """
            SELECT date_trunc('week', e.ts)::DATE AS week, e.parent AS epic,
                   max(i.summary) AS summary,
                   count(*) FILTER (WHERE kind = 'added') AS added,
                   count(*) FILTER (WHERE kind = 'removed') AS removed,
                   added - removed AS net_scope,
                   count(*) FILTER (WHERE kind = 'delivered') AS delivered,
                   count(*) FILTER (WHERE kind = 'dropped') AS dropped
            FROM events e LEFT JOIN issues i ON i.key = e.parent
            WHERE reason = 'Epic' AND e.ts IS NOT NULL
            GROUP BY week, e.parent ORDER BY week DESC, epic
        """,
    ),
    Chart(
        key="epic_history_coverage",
        section="Commitments",
        title="Epic history coverage",
        kind="table",
        caption="Events use the report period and snapshot cutoff. Missing, inconsistent or "
                "unordered parent histories are ticket counts independent of the period. Missing "
                "or contradictory evidence is not assigned to an epic. Known non-epic parents "
                "and known absence of a parent are separate from unknown parentage. Unknown "
                "issue classifications are excluded from confirmed event totals. Even complete "
                "stored changelogs cannot establish changes that Jira never recorded.",
        options={"headers": ["reason", "unit", "count"], "sortable": True},
        sql=EPIC_EVENTS_SQL + """
            SELECT reason, CASE WHEN kind = 'history_gap' THEN 'tickets' ELSE 'events' END AS unit,
                   count(*) AS count FROM events GROUP BY reason, unit
            UNION ALL
            SELECT 'Unknown issue classification', 'tickets', count(DISTINCT key)
            FROM epic_events WHERE is_subtask IS NULL
            HAVING count(DISTINCT key) > 0
            ORDER BY unit, reason
        """,
    ),
    Chart(
        key="subtasks_by_parent",
        section="Commitments",
        title="Subtasks by direct parent",
        kind="hbars",
        caption="Current distinct confirmed subtasks, grouped by their actual direct parent. "
                "Parent keys outside the report remain labels; no epic ancestry is inferred. "
                "The 40 largest groups are shown. Dropped work is not completion.",
        options={"labels": "parent", "series": ["subtasks_completed", "dropped", "open"]},
        sql="""
            SELECT coalesce(i.parent, '[no parent]') ||
                       CASE WHEN p.summary IS NULL THEN '' ELSE '  ' || p.summary END AS parent,
                   count(*) FILTER (WHERE i.status_category = 'done' AND NOT i.abandoned)
                       AS subtasks_completed,
                   count(*) FILTER (WHERE i.abandoned) AS dropped,
                   count(*) FILTER (WHERE i.status_category <> 'done') AS open
            FROM issues i LEFT JOIN issues p ON p.key = i.parent
            WHERE i.is_subtask AND (in_window(i.created) OR in_window(i.resolved))
            GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 40
        """,
    ),
    Chart(
        key="issue_classification",
        section="Commitments",
        title="Issue classification coverage",
        kind="table",
        caption="All scoped tickets, ignoring the time window so older open work remains visible. "
                "Unknown means no boolean subtask flag and is excluded from both delivery totals "
                "and subtask totals. "
                "Classification uses latest fetched metadata, independently of parent presence.",
        options={"headers": ["non_subtasks", "subtasks", "unknown", "total"], "sortable": True},
        sql="""
            SELECT count(*) FILTER (WHERE is_subtask = FALSE) AS non_subtasks,
                   count(*) FILTER (WHERE is_subtask) AS subtasks,
                   count(*) FILTER (WHERE is_subtask IS NULL) AS unknown,
                   count(*) AS total
            FROM issues
        """,
    ),
    Chart(
        key="type_mix",
        section="Retrospective",
        title="Ticket type mix per month",
        kind="stacked",
        caption="Ticket types by creation month. Type alone does not tell "
                "whether work was planned or an interruption.",
        options={"x": "month", "band": "type", "value": "tickets", "interactive": True},
        # ::DATE for the same reason as created_vs_closed: date_trunc returns a
        # TIMESTAMP and the tick label is the value's own str().
        sql="""
            SELECT date_trunc('month', created)::DATE AS month, type,
                   count(*) AS tickets
            FROM issues i
            WHERE (in_window(i.created) OR in_window(i.resolved))
            GROUP BY 1, 2
            ORDER BY 1, 2
        """,
    ),
    Chart(
        key="rework_per_sprint",
        section="Retrospective",
        title="Rework per sprint",
        kind="hbars",
        caption="Transitions that moved a ticket backwards through the workflow. "
                "The single best retro chart, and one no built-in report draws.",
        options={"labels": "sprint", "series": ["backward_moves"]},
        # Attributed by when the transition happened, not by the ticket's latest
        # sprint: a backward move belongs to the sprint it occurred in.
        sql="""
            SELECT s.sprint_name AS sprint, count(*) AS backward_moves
            FROM rework r
            JOIN issue_sprints s
              ON s.key = r.key AND r.ts >= s.start AND r.ts < s."end"
            WHERE in_window(r.ts)
            GROUP BY 1
            ORDER BY min(s.start) DESC
        """,
        # From the first live run: 64 tickets carried rework and the project used
        # no sprints, so this drew a bare "no data" that reads as "no rework",
        # the opposite of the truth. Counted in tickets rather than transitions
        # because that is the unit coverage_strip's wording uses.
        coverage="""
            SELECT (SELECT count(DISTINCT r.key) FROM rework r
                    JOIN issue_sprints s
                      ON s.key = r.key AND r.ts >= s.start AND r.ts < s."end"
                    WHERE in_window(r.ts)),
                   (SELECT count(DISTINCT key) FROM rework WHERE in_window(ts))
        """,
    ),
    Chart(
        key="carry_over",
        section="Commitments",
        title="Carried into each sprint",
        kind="hbars",
        caption="Tickets that were already in an earlier sprint. Persistent "
                "carry-over means the sprint is being planned optimistically.",
        options={"labels": "sprint", "series": ["carried"]},
        sql="""
            SELECT sprint_name AS sprint, count(DISTINCT key) AS carried
            FROM issue_sprints
            WHERE ordinal > 1 AND in_window(start)
            GROUP BY 1
            ORDER BY min(start) DESC
        """,
        # Same reason as rework_per_sprint: with no sprints anywhere this drew an
        # empty chart rather than saying the project does not use them.
        coverage="""
            SELECT (SELECT count(DISTINCT key) FROM issue_sprints WHERE in_window(start)),
                   (SELECT count(*) FROM issues i WHERE in_window(i.created)
                                                     OR in_window(i.resolved))
        """,
    ),
    Chart(
        key="carried_sprints",
        section="Attention today",
        title="Active / available: sprints carried",
        kind="table",
        caption="Open tickets planned into more than one sprint, worst first, with "
                "the date they were first committed. Carried into each sprint "
                "counts how many; this names them. It does not know why: work "
                "parked by agreement looks the same here as work quietly rolling.",
        options={"headers": ["key", "summary", "status", "sprints", "since"],
                 "shade": "sprints", "sortable": True, "links": ["key"]},
        sql="""
            SELECT i.key,
                   -- Truncated here for aging_wip's reason: no per-cell tooltip.
                   CASE WHEN length(i.summary) > 60
                        THEN left(i.summary, 59) || '…' ELSE i.summary END AS summary,
                   i.status,
                   count(DISTINCT sp.sprint_id) AS sprints,
                   -- Sprints run in parallel here, so the count above is
                   -- commitments rather than fortnights, and this carries elapsed
                   -- time instead.
                   min(sp.start)::DATE AS since
            FROM issues i
            JOIN issue_sprints sp ON sp.key = i.key
            -- A membership with no window is a board column, not a sprint: this
            -- instance reports "Refined Backlog" through the same field, and
            -- counting it adds a phantom sprint to every ticket parked there,
            -- which is exactly the population being ranked.
            WHERE attention_group(i.status, i.status_category) = 'active' AND sp.start IS NOT NULL
            GROUP BY 1, 2, 3
            HAVING count(DISTINCT sp.sprint_id) > 1
            -- key last, so the order is total: 23 open tickets share both
            -- sprints and since here, and without it the cap kept an arbitrary
            -- subset of them and a different one on the next render.
            ORDER BY sprints DESC, since, i.key
            LIMIT 40
        """,
    ),
    Chart(
        key="cycle_per_sprint",
        section="Retrospective",
        title="Cycle time per sprint",
        kind="hbars",
        caption="Median and 85th percentile days per sprint. Tightening is the "
                "thing to look for, not the absolute value.",
        options={"labels": "sprint", "series": ["median_days", "p85_days"]},
        # Attributed to the ticket's LAST sprint rather than to whichever sprint
        # window contains its resolution. Work routinely closes after the sprint
        # that carried it (PROJ-1 resolves the day after its sprint ends), and
        # the window version dropped every such ticket, leaving the chart empty
        # while its coverage still reported 100%.
        sql="""
            WITH last_sprint AS (
                SELECT key, sprint_name, start,
                       row_number() OVER (PARTITION BY key ORDER BY ordinal DESC) AS rn
                FROM issue_sprints
            )
            SELECT s.sprint_name AS sprint,
                   quantile_cont(c.cycle_days, 0.5) AS median_days,
                   quantile_cont(c.cycle_days, 0.85) AS p85_days
            FROM cycle_times c
            JOIN last_sprint s ON s.key = c.key AND s.rn = 1
            WHERE in_window(c.resolved)
            GROUP BY 1
            ORDER BY min(s.start) DESC
        """,
        # Counts what the chart plots (cycle times that have a sprint) over what it
        # would plot if every ticket had one, not sprint membership over all issues.
        coverage="""
            SELECT (SELECT count(*) FROM cycle_times c
                    WHERE in_window(c.resolved) AND EXISTS
                      (SELECT 1 FROM issue_sprints s WHERE s.key = c.key)),
                   (SELECT count(*) FROM cycle_times WHERE in_window(resolved))
        """,
    ),
    Chart(
        key="points_committed_vs_closed",
        section="Retrospective",
        title="Story points committed versus closed, per sprint",
        kind="hbars",
        caption="Confirmed non-subtask points. Committed is work present at sprint start. "
                "Closed sums closure events, so reclosed tickets count again. Closed is "
                "credited to the sprint that was running when the ticket closed, "
                "which is not always the sprint it belonged to. Sprint lengths "
                "differ here, so read these as totals rather than as a rate.",
        options={"labels": "sprint", "series": ["committed", "closed"],
                 # Closures, not tickets: a ticket that was reopened and closed
                 # again is two closures, and "of N tickets" would be a false
                 # sentence about the population this actually measures.
                 "unit": "closures"},
        sql="""
            WITH windows AS (
                -- One row per sprint. sprint_windows can carry two rows for one
                -- sprint when it was renamed, because each issue embeds the name
                -- as it stood when that issue was captured, for example
                -- "Team Sprint 6" and "Team Sprint 6 (revised)".
                SELECT sprint_id, max(sprint_name) AS sprint_name, min(start) AS start
                FROM sprint_windows GROUP BY sprint_id
            ),
            committed AS (
                SELECT sc.sprint_id, sum(i.story_points) AS points
                FROM sprint_commitment sc JOIN issues i ON i.key = sc.key
                -- > 0, not IS NOT NULL: an unestimated ticket is stored as 0 here.
                WHERE i.is_subtask = FALSE AND sc.committed AND i.story_points > 0
                GROUP BY 1
            ),
            closed AS (
                SELECT ms.sprint_id, sum(i.story_points) AS points
                FROM mutation_sprint ms
                JOIN closures c ON c.key = ms.key AND c.ts = ms.ts AND ms.kind = 'status'
                JOIN issues i ON i.key = ms.key
                WHERE i.is_subtask = FALSE AND NOT c.abandoned AND i.story_points > 0
                GROUP BY 1
            )
            SELECT w.sprint_name AS sprint,
                   coalesce(cm.points, 0) AS committed,
                   coalesce(cl.points, 0) AS closed
            FROM windows w
            LEFT JOIN committed cm ON cm.sprint_id = w.sprint_id
            LEFT JOIN closed cl ON cl.sprint_id = w.sprint_id
            -- Windowed on the sprint's own start, not on each closure's timestamp:
            -- the two bars have to describe the same sprint or the comparison lies.
            WHERE in_window(w.start)
              AND (cm.points IS NOT NULL OR cl.points IS NOT NULL)
            ORDER BY w.start DESC
        """,
        # Closures actually summed over closures that could be, matching
        # points_vs_cycle: a closure with no estimate never reaches the chart.
        coverage="""
            SELECT count(*) FILTER (WHERE i.story_points > 0), count(*)
            FROM mutation_sprint ms
            JOIN closures c ON c.key = ms.key AND c.ts = ms.ts AND ms.kind = 'status'
            JOIN issues i ON i.key = ms.key
            WHERE i.is_subtask = FALSE AND NOT c.abandoned AND in_window(ms.ts)
        """,
        tier="points",
    ),
    Chart(
        key="points_vs_cycle",
        section="Retrospective",
        title="Story points versus actual cycle time",
        kind="scatter",
        caption="Whether the estimates carry information. If the cloud is flat, "
                "the points are ritual. The slowest 5% are left off, because "
                "one ticket open for 655 days flattened every other ticket onto "
                "the x axis.",
        options={"x": "story_points", "y": "cycle_days", "interactive": True,
                 "guides_sql": """
            SELECT quantile_cont(cycle_days, 0.5), quantile_cont(cycle_days, 0.85)
            FROM cycle_times
        """},
        sql="""
            -- The y axis is clipped at the 95th percentile. Median cycle time is
            -- 6 days and the maximum is 655, so on a full axis 84% of the cloud
            -- sits in the bottom 5% of the plot and reads as a single line. The
            -- clip is computed over the same rows that are plotted, so it moves
            -- with the since window rather than being a number written here.
            WITH plotted AS (
                SELECT i.story_points, c.cycle_days
                FROM issues i JOIN cycle_times c ON c.key = i.key
                -- > 0 rather than IS NOT NULL: this instance stores an unestimated
                -- ticket as 0, not NULL, so IS NOT NULL reported 100% coverage while
                -- 69% of tickets carried no estimate and 131 of 309 plotted points
                -- sat on the x axis at zero.
                WHERE i.story_points > 0 AND in_window(c.resolved)
            )
            -- One CTE, so the population is stated once. Stating it twice let an
            -- edit to the ceiling's copy skew the clip with no test to notice.
            SELECT * FROM plotted
            WHERE cycle_days <= (SELECT quantile_cont(cycle_days, 0.95) FROM plotted)
            ORDER BY story_points
        """,
        # Rows actually plotted over rows that could be, not points-present over all
        # issues: a ticket with points but no cycle time never reaches this chart.
        coverage="""
            SELECT (SELECT count(*) FROM issues i JOIN cycle_times c ON c.key = i.key
                    WHERE i.story_points > 0 AND in_window(c.resolved)),
                   (SELECT count(*) FROM cycle_times WHERE in_window(resolved))
        """,
        tier="points",
    ),
    # Do not plot `timespent_s` here. It looks like the effort measure these two
    # charts want, and it is not: an addon logs it automatically and misfires.
    # Measured on the live instance, 15 of 421 tickets log more hours than the
    # ticket was open at all, 18% log more than eight hours per elapsed day, and
    # the most repeated value is exactly 86400 seconds, a timer that started and
    # never stopped. Its correlation with cycle time is 0.15, so it is not even
    # tracking elapsed time. Every chart here reads Jira's own changelog instead,
    # which Jira writes rather than an addon.
    Chart(
        key="sprint_landing_rate",
        section="Retrospective",
        title="Tickets landing inside one sprint, by story point",
        kind="hbars",
        caption="Whether an estimate predicts delivery. Two shares per estimate: "
                "tickets that finished in the sprint they were committed to, and "
                "tickets that were still open five sprints later. Closed tickets "
                "only, because an open one has no final count yet.",
        # Shares, not the mean number of sprints. The mean reported 2.2 to 2.5 at
        # every estimate and read as "the estimate tells you nothing", which the
        # same rows contradict: 1-pointers land in one sprint 63% of the time
        # against 35% for 3-pointers. A thin tail of 1-pointers running to ten
        # sprints was dragging their mean up to meet the larger estimates.
        options={"labels": "points",
                 "series": ["in one sprint", "five or more"], "unit": "tickets"},
        sql="""
            WITH spanned AS (
                -- DISTINCT sprint_id, not a row count: issue_sprints carries one
                -- row per sprint membership and a ticket re-added to the same
                -- sprint would otherwise count twice.
                SELECT key, count(DISTINCT sprint_id) AS n FROM issue_sprints
                GROUP BY key
            )
            SELECT printf('%g pt (n=%d)', i.story_points, count(*)) AS points,
                   round(100.0 * count(*) FILTER (WHERE s.n = 1)
                         / count(*), 0) AS "in one sprint",
                   round(100.0 * count(*) FILTER (WHERE s.n >= 5)
                         / count(*), 0) AS "five or more"
            FROM issues i
            JOIN spanned s ON s.key = i.key
            -- Joined to cycle_times so this chart and points_vs_cycle describe the
            -- same population: closed tickets carrying a real estimate.
            JOIN cycle_times c ON c.key = i.key
            WHERE i.story_points > 0 AND in_window(c.resolved)
            GROUP BY i.story_points
            ORDER BY i.story_points
        """,
        # Tickets with a sprint history over tickets that could have one, so a
        # project whose tickets never enter a sprint says so rather than drawing
        # an empty chart.
        coverage="""
            SELECT count(*) FILTER (WHERE i.key IN (SELECT key FROM issue_sprints)),
                   count(*)
            FROM issues i JOIN cycle_times c ON c.key = i.key
            WHERE i.story_points > 0 AND in_window(c.resolved)
        """,
        tier="points",
    ),
]


# The same SQL and ordering for each population; split before each table's cap.
for _key in ("aging_wip", "carried_sprints"):
    _chart = next(c for c in CHARTS if c.key == _key)
    _index = CHARTS.index(_chart)
    _caption = (("Days in the current status, oldest first. " if _key == "aging_wip" else
                 "Tickets committed to more than one dated sprint, most sprints first, "
                 "with the date of first commitment. ")
                + "Eligible for attention, not necessarily being worked on. "
                "Parked means explicitly configured deferred statuses. Unclassified means "
                "parking is unconfirmed, or the status or category is unfamiliar. "
                "Each table shows up to 40 tickets; counts above are uncapped. "
                "Ignores the since window.")
    CHARTS[_index] = _chart._replace(caption=_caption)
    for _group, _label in (("parked", "Parked"), ("unclassified", "Unclassified")):
        _variant = _chart._replace(
            key=f"{_key}_{_group}", title=_chart.title.replace("Active / available", _label),
            caption=_caption, sql=_chart.sql.replace("= 'active'", f"= '{_group}'"))
        CHARTS.insert(_index + 1, _variant)
        WINDOW_EXEMPT[_variant.key] = WINDOW_EXEMPT[_key]
CHARTS.insert(0, Chart(
    key="attention_counts", section="Attention today", title="Open work by attention group",
    kind="table", options={"headers": ["active", "parked", "unclassified"], "sortable": True},
    caption="Uncapped counts across the current scope. Active means available for attention, "
            "not necessarily in progress. Parking must be configured explicitly; "
            "unconfirmed parking or unfamiliar statuses and categories remain unclassified.",
    sql="""WITH classified AS (
               SELECT attention_group(status, status_category) AS attention FROM issues
           )
           SELECT count(*) FILTER (WHERE attention = 'active') AS active,
                  count(*) FILTER (WHERE attention = 'parked') AS parked,
                  count(*) FILTER (WHERE attention = 'unclassified') AS unclassified
           FROM classified""",
))
WINDOW_EXEMPT["attention_counts"] = "all currently open work, including older tickets"


# One calendar year, chosen with the year control (default: the latest year with
# finished work). Counts come with the keys behind them, so each number can be
# checked in the tracker. Keys only: no titles, which can name things that do not
# belong on a shared page. See the `finished` view for what finished means.
_IN_YEAR = "year(t.ts) = (SELECT year FROM review_year)"
_YEAR_CAPTION = " Covers the chosen calendar year and ignores the since window."
_YEAR_CHARTS = [
    Chart(
        key="year_finished", section="Year in review", title="Finished tickets by type",
        kind="table", options={"headers": ["type", "finished", "keys"], "sortable": True},
        caption="Tickets whose last move into the final status fell in the year and that "
                "are still there. Epics are the Epic row. Not the same as tickets touched "
                "in the year." + _YEAR_CAPTION,
        sql="""SELECT type, count(*) AS finished, string_agg(key, ', ' ORDER BY key) AS keys
               FROM finished_in_year GROUP BY type ORDER BY finished DESC, type""",
    ),
    Chart(
        key="year_cycle_time", section="Year in review", title="Median time to finish",
        kind="table", options={"headers": ["median_days", "tickets", "keys"], "sortable": True},
        caption="Days from first entering the start status to resolution, for tickets "
                "finished in the year. Tickets that never entered the start status or have "
                "no resolution date are not in it, so the count can be lower than the "
                "finished total."
                + _YEAR_CAPTION,
        sql="""SELECT round(median(c.cycle_days), 1) AS median_days, count(*) AS tickets,
                      string_agg(f.key, ', ' ORDER BY f.key) AS keys
               FROM finished_in_year f JOIN cycle_times c USING (key)
               HAVING count(*) > 0""",
    ),
    Chart(
        key="year_reviews", section="Year in review", title="Reviews",
        kind="table", options={"headers": ["reviews", "tickets", "keys"], "sortable": True},
        caption="Status transitions out of the review status. A ticket sent back and "
                "reviewed again counts each time. Not split by person: the report "
                "does not compare individuals." + _YEAR_CAPTION,
        sql=f"""SELECT count(*) AS reviews, count(DISTINCT t.key) AS tickets,
                       string_agg(DISTINCT t.key, ', ' ORDER BY t.key) AS keys
                FROM transitions t
                WHERE t.from_status = (SELECT review_status FROM sync_state) AND {_IN_YEAR}
                HAVING count(*) > 0""",
    ),
    Chart(
        key="year_people", section="Year in review", title="People who moved tickets",
        kind="table", options={"headers": ["people"], "sortable": True},
        caption="Distinct people who made at least one status transition. A count only, "
                "no names." + _YEAR_CAPTION,
        sql=f"""SELECT count(DISTINCT t.author_id) AS people FROM transitions t
                WHERE {_IN_YEAR} AND t.author_id IS NOT NULL
                HAVING count(*) > 0""",
    ),
    Chart(
        key="year_months", section="Year in review", title="Finished tickets by month",
        kind="table", options={"headers": ["month", "finished", "keys"], "sortable": True},
        caption="The first row is the busiest month; ties are listed in calendar order."
                + _YEAR_CAPTION,
        sql="""SELECT strftime(finished_at, '%Y-%m') AS month, count(*) AS finished,
                      string_agg(key, ', ' ORDER BY key) AS keys
               FROM finished_in_year GROUP BY 1 ORDER BY finished DESC, month""",
    ),
]
CHARTS.extend(_YEAR_CHARTS)
WINDOW_EXEMPT.update({c.key: "covers the chosen calendar year" for c in _YEAR_CHARTS})
