from datetime import datetime, timezone

from scripts.team_metrics import ci_health, planning, report, summarize

NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)
PRS = [
    {"author": {"login": "anna"}, "createdAt": "2026-11-18T10:00:00Z", "mergedAt": "2026-11-18T16:00:00Z",
     "additions": 120, "deletions": 30},
    {"author": {"login": "boris"}, "createdAt": "2026-11-17T10:00:00Z", "mergedAt": "2026-11-19T10:00:00Z",
     "additions": 500, "deletions": 20},
    {"author": {"login": "anna"}, "createdAt": "2026-11-01T10:00:00Z", "mergedAt": "2026-11-02T10:00:00Z",
     "additions": 10, "deletions": 0},  # старше недели — не считается
]


def test_summary_counts_last_week_only():
    m = summarize(PRS, 7, NOW)
    assert m["merged"] == 2
    assert m["median_hours_to_merge"] == 27.0
    assert m["big_prs_over_400"] == 1
    assert m["by_author"] == {"anna": 1, "boris": 1}
    assert "Слито PR" in report(m, 7)


def test_empty_week():
    assert "нет" in report(summarize([], 7, NOW), 7)


def test_ci_fail_rate():
    runs = [{"conclusion": "success", "createdAt": "2026-11-19T10:00:00Z"},
            {"conclusion": "failure", "createdAt": "2026-11-18T10:00:00Z"},
            {"conclusion": "failure", "createdAt": "2026-11-01T10:00:00Z"},  # старше недели
            {"conclusion": "", "createdAt": "2026-11-19T11:00:00Z"}]         # ещё идёт
    ci = ci_health(runs, 7, NOW)
    assert ci == {"runs": 2, "failed": 1, "fail_rate": 0.5}
    assert "упало 1 (50 %)" in report(summarize(PRS, 7, NOW), 7, ci)

def test_planning_separates_blockers_and_drafts():
    pr = {"number": 45, "isDraft": False, "author": {"login": "anna"}, "updatedAt": "2026-11-18T00:00:00Z",
          "mergeable": "CONFLICTING", "reviewDecision": "", "headRefName": "feat/SCRUM-26-review",
          "title": "review | <img>"}
    issue = {"title": "[Блокер] аппаратный стенд", "updatedAt": pr["updatedAt"], "assignees": [], "number": 19}
    task = {"k": "SCRUM-86", "t": "Задача", "l": ["mvp"], "s": "Показ", "c": "new", "owner": "dm"}
    result = planning([pr, dict(pr, number=46, isDraft=True)], [issue], [task, dict(task, c="done")], NOW)
    assert "Осталось для MVP — 1" in result and "@dm" in result
    assert "разрешить конфликт" in result and "черновик" in result
    assert result.count("**48 ч**") == 1 and "SCRUM-26" in result and "<img>" not in result
    assert "назначить ответственного" in result and "/issues/19" in result


def test_ci_excludes_cancelled_and_counts_timeouts():
    runs = [{"createdAt": "2026-11-18T00:00:00Z", "conclusion": s} for s in ("cancelled", "timed_out", "success")]
    assert ci_health(runs, 7, NOW) == {"runs": 2, "failed": 1, "fail_rate": 0.5}
