"""Year in review, from synthetic histories only.

Statuses run To Do, In Progress, Review, Done, Dropped, the last being the abandoned
status, so the final status of the order is not the last entry.
Every timestamp is 09:00 unless a boundary case needs otherwise.
"""
import json
from datetime import datetime

import charts
import test_helpers
import urd

ORDER = "To Do,In Progress,Review,Done,Dropped"
PEOPLE = {"a": "Alder", "b": "Birch", "c": "Cedar", "d": "Dara"}


def _move(day, who, before, after, hid, hour="09:00:00"):
    return {"id": str(hid), "created": f"{day}T{hour}.000+0000",
            "author": {"accountId": who, "displayName": PEOPLE[who]},
            "items": [{"field": "status", "fromString": before, "toString": after}]}


def _edit(day, who, hid):
    return {"id": str(hid), "created": f"{day}T09:00:00.000+0000",
            "author": {"accountId": who, "displayName": PEOPLE[who]},
            "items": [{"field": "assignee", "fromString": None, "toString": "x"}]}


def _issue(con, key, kind, status, resolved, moves, updated="2026-02-01", component="TEAM",
           parent=None):
    category = "done" if status in ("Done", "Dropped") else "indeterminate"
    fields = {
        "summary": "Synthetic work", "issuetype": {"name": kind, "subtask": False},
        "status": {"name": status, "statusCategory": {"key": category}},
        "created": "2024-01-01T09:00:00.000+0000",
        "updated": f"{updated}T09:00:00.000+0000",
        "resolutiondate": resolved and f"{resolved}.000+0000",
        "components": [{"name": component}], "parent": parent and {"key": parent},
    }
    raw = {"key": key, "fields": fields,
           "changelog": {"histories": moves, "total": len(moves)}}
    con.execute("INSERT INTO raw_issues VALUES (?, ?, ?, ?)",
                [key, fields["updated"], datetime(2026, 2, 1, 11), json.dumps(raw)])


def _db():
    con = urd.open_db(":memory:")
    con.executemany("INSERT INTO statuses VALUES (?, ?)", [
        ("To Do", "new"), ("In Progress", "indeterminate"), ("Review", "indeterminate"),
        ("Done", "done"), ("Dropped", "done")])
    urd.save_scope(con, last_sync_at="2026-02-01T12:00:00Z", site="example.invalid")

    # Plain finish in March, with a review by b.
    _issue(con, "SYN-1", "Story", "Done", "2025-03-10T09:00:00", [
        _move("2025-03-03", "a", "To Do", "In Progress", 1),
        _move("2025-03-05", "a", "In Progress", "Review", 2),
        _move("2025-03-10", "b", "Review", "Done", 3)])
    # Finished the year before and edited in 2025: `updated` counts it, finishing does not.
    _issue(con, "SYN-2", "Story", "Done", "2024-12-20T09:00:00", [
        _move("2024-12-19", "d", "In Progress", "Review", 4),
        _move("2024-12-20", "d", "Review", "Done", 5),
        _edit("2025-02-01", "a", 6)], updated="2025-02-01")
    # Finished in February, reopened, finished again in April: counts once, in April.
    _issue(con, "SYN-3", "Bug", "Done", "2025-04-15T09:00:00", [
        _move("2025-01-20", "a", "To Do", "In Progress", 7),
        _move("2025-02-10", "a", "In Progress", "Done", 8),
        _move("2025-03-01", "c", "Done", "In Progress", 9),
        _move("2025-03-20", "c", "In Progress", "Review", 10),
        _move("2025-04-15", "c", "Review", "Done", 11)])
    # Finished in February, reopened and still open.
    _issue(con, "SYN-4", "Story", "In Progress", None, [
        _move("2025-02-01", "a", "To Do", "In Progress", 12),
        _move("2025-02-05", "a", "In Progress", "Review", 13),
        _move("2025-02-10", "b", "Review", "Done", 14),
        _move("2025-03-01", "b", "Done", "In Progress", 15)])
    # Done, then dropped.
    _issue(con, "SYN-5", "Task", "Dropped", "2025-05-01T09:00:00", [
        _move("2025-04-01", "a", "To Do", "In Progress", 16),
        _move("2025-04-20", "a", "In Progress", "Done", 17),
        _move("2025-05-01", "a", "Done", "Dropped", 18)])
    # An epic, with a child inside it.
    _issue(con, "SYN-6", "Epic", "Done", "2025-06-30T09:00:00", [
        _move("2025-06-01", "a", "To Do", "In Progress", 19),
        _move("2025-06-30", "a", "In Progress", "Done", 20)])
    _issue(con, "SYN-10", "Story", "Done", "2025-06-12T09:00:00", [
        _move("2025-06-12", "a", "To Do", "Done", 21)], parent="SYN-6")
    # The first instant of the next year is outside 2025; the last day of 2025 is inside.
    _issue(con, "SYN-7", "Story", "Done", "2026-01-01T00:00:00", [
        _move("2025-12-30", "a", "To Do", "In Progress", 22),
        _move("2026-01-01", "a", "In Progress", "Done", 23, hour="00:00:00")])
    _issue(con, "SYN-8", "Story", "Done", "2025-12-31T09:00:00", [
        _move("2025-12-21", "a", "To Do", "In Progress", 24),
        _move("2025-12-31", "a", "In Progress", "Done", 25)])
    # The first instant of 2025 is inside it. No start status, so no cycle time.
    _issue(con, "SYN-9", "Task", "Done", "2025-01-01T00:00:00", [
        _move("2025-01-01", "a", "To Do", "Done", 26, hour="00:00:00")])
    # Another component.
    _issue(con, "SYN-11", "Story", "Done", "2025-07-01T09:00:00", [
        _move("2025-07-01", "a", "To Do", "Done", 27)], component="OTHER")
    urd.derive(con, ORDER, "In Progress", "Review", "Dropped")
    return con


def _rows(con, key):
    chart = next((c for c in charts.CHARTS if c.key == key), None)
    assert chart is not None, f"missing chart: {key}"
    result = con.execute(chart.sql)
    return [dict(zip([d[0] for d in result.description], row, strict=True))
            for row in result.fetchall()]


def _year(con, year):
    con.execute("DELETE FROM report_year")
    if year:
        con.execute("INSERT INTO report_year VALUES (?)", [year])


def test_the_default_year_is_the_most_recent_one_with_finished_work():
    con = _db()
    try:
        assert _rows(con, "year_finished") == [
            {"type": "Story", "finished": 1, "keys": "SYN-7"}]
        _year(con, 2025)
        assert _rows(con, "year_finished") != [
            {"type": "Story", "finished": 1, "keys": "SYN-7"}]
    finally:
        con.close()


def test_finished_means_last_move_into_the_final_status_and_still_there():
    con = _db()
    try:
        _year(con, 2025)
        rows = {r["type"]: r for r in _rows(con, "year_finished")}
        # SYN-2 was only edited in 2025, SYN-4 was reopened, SYN-5 was dropped, SYN-7 is 2026,
        # SYN-11 is another component only once filtered (checked below), here it counts.
        assert rows["Story"]["keys"] == "SYN-1, SYN-10, SYN-11, SYN-8"
        assert rows["Bug"]["keys"] == "SYN-3"
        assert rows["Epic"]["keys"] == "SYN-6"
        assert rows["Task"]["keys"] == "SYN-9"
        assert {t: r["finished"] for t, r in rows.items()} == {
            "Story": 4, "Bug": 1, "Epic": 1, "Task": 1}
    finally:
        con.close()


def test_the_component_filter_and_epic_exclusion_apply():
    con = _db()
    try:
        _year(con, 2025)
        urd.set_report_components(con, ["TEAM"])
        urd.set_excluded_epics(con, ["SYN-6"])
        rows = {r["type"]: r["keys"] for r in _rows(con, "year_finished")}
        assert rows == {"Story": "SYN-1, SYN-8", "Bug": "SYN-3", "Task": "SYN-9"}
    finally:
        con.close()


def test_median_cycle_time_comes_from_the_cycle_times_view():
    con = _db()
    try:
        _year(con, 2025)
        urd.set_report_components(con, ["TEAM"])
        # SYN-1 7 days, SYN-3 85 (first start to final finish), SYN-6 29, SYN-8 10.
        # SYN-9 and SYN-10 never entered the start status, so they have none.
        assert _rows(con, "year_cycle_time") == [
            {"median_days": 19.5, "tickets": 4, "keys": "SYN-1, SYN-3, SYN-6, SYN-8"}]
    finally:
        con.close()


def test_reviews_count_moves_out_of_review_without_naming_anyone():
    con = _db()
    try:
        _year(con, 2025)
        # SYN-1 and SYN-4 by b, SYN-3 by c. SYN-2's review was in 2024.
        assert _rows(con, "year_reviews") == [
            {"reviews": 3, "tickets": 3, "keys": "SYN-1, SYN-3, SYN-4"}]
    finally:
        con.close()


def test_people_is_a_count_of_status_transition_authors_in_the_year():
    con = _db()
    try:
        _year(con, 2025)
        # a, b and c. Dara only moved a ticket in 2024.
        assert _rows(con, "year_people") == [{"people": 3}]
    finally:
        con.close()


def test_busiest_month_leads_and_every_month_is_listed():
    con = _db()
    try:
        _year(con, 2025)
        urd.set_report_components(con, ["TEAM"])
        rows = _rows(con, "year_months")
        assert rows[0] == {"month": "2025-06", "finished": 2, "keys": "SYN-10, SYN-6"}
        assert [(r["month"], r["finished"]) for r in rows] == [
            ("2025-06", 2), ("2025-01", 1), ("2025-03", 1), ("2025-04", 1), ("2025-12", 1)]
    finally:
        con.close()


def test_the_year_control_sets_the_section_and_a_bad_year_is_reported():
    registry = test_helpers.registry()
    test_helpers.synced(registry)
    client = test_helpers.client(registry)
    page = client.get("/alpha/?section=year&year=2025").get_data(as_text=True)
    assert 'name="year"' in page and 'value="2025"' in page
    assert "Finished tickets" in page
    bad = client.get("/alpha/?section=year&year=soon")
    assert bad.status_code == 200
    assert "soon" in bad.get_data(as_text=True)


def test_a_review_counts_in_the_year_it_ends():
    """A review is the move out of the review status: one that starts in December
    and ends in January is January's, and one still under way is not counted yet."""
    con = urd.open_db(":memory:")
    try:
        con.executemany("INSERT INTO statuses VALUES (?, ?)", [
            ("To Do", "new"), ("In Progress", "indeterminate"),
            ("Review", "indeterminate"), ("Done", "done"), ("Dropped", "done")])
        _issue(con, "SYN-20", "Story", "Done", "2026-01-02T09:00:00", [
            _move("2025-12-30", "a", "In Progress", "Review", 1),
            _move("2026-01-02", "b", "Review", "Done", 2)])
        _issue(con, "SYN-21", "Story", "Review", None, [
            _move("2025-11-03", "a", "In Progress", "Review", 3)])
        urd.derive(con, ORDER, "In Progress", "Review", "Dropped")
        _year(con, 2025)
        assert _rows(con, "year_reviews") == []
        _year(con, 2026)
        assert _rows(con, "year_reviews") == [{"reviews": 1, "tickets": 1, "keys": "SYN-20"}]
    finally:
        con.close()


if __name__ == "__main__":
    for name, fn in sorted(globals().copy().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok {name}")
    print("year in review checks passed")
