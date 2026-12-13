"""The single-process scheduler runs each sweep on its interval and survives failures."""
from quote_recovery.serve import schedule, tick


def test_tick_runs_due_jobs_and_survives_errors():
    calls = []

    def boom():
        raise RuntimeError("HubSpot down")

    jobs = [("a", 60, lambda: calls.append("a")), ("b", 600, boom)]
    last = {}
    assert tick(jobs, last, 0) == ["a"]  # b failed but did not stop a
    assert tick(jobs, last, 30) == []
    assert tick(jobs, last, 61) == ["a"]
    assert calls == ["a", "a"]


def test_schedule_has_all_three_sweeps(make_env):
    env = make_env()
    names = [n for n, _, _ in schedule(env.app)]
    assert names == ["stage-watch", "quote-sent-sweep", "research-sweep"]
    assert tick(schedule(env.app), {}, 0) == names  # all run against the fake HubSpot
