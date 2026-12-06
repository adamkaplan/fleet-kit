"""The pure CI-queue measurement functions of bin/switchboard/reminders.py (strangler copy; the daemon calls these through its wrappers and
keeps the `_legacy_` bodies; parity tests in tests/switchboard/test_fleetkit_ci_queue.py).

Here: `_ci_time`, `_ci_peak`, `ci_queue_measure`, `ci_queue_lines`, `ci_queue_platform_paths` and `ci_queue_workflow_jobs`. The two path
readers read only the files they are given (a platform-paths file, a workflow directory). The network fetch functions stay in the daemon.
Nothing here reads a clock: `now` is a parameter.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

CI_QUEUE_GATE_FEEDERS = ("plan",)   # a job no gate names but that builds the matrix of the jobs a gate does name: never a cut candidate

__all__ = ["ci_time", "ci_peak", "ci_queue_measure", "ci_queue_lines", "ci_queue_platform_paths", "ci_queue_workflow_jobs"]


def ci_time(text):
    """Epoch seconds of an Actions timestamp, or None when it is absent."""
    if not isinstance(text, str) or not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def ci_peak(spans, now):
    """The most intervals open at one instant. `spans` are (start, end or None); None runs to now. At one instant an end is counted before a start."""
    events = []
    for start, end in spans:
        events.append((start, 1))
        events.append((now if end is None else end, -1))
    open_now = peak = 0
    for _, step in sorted(events):
        open_now += step
        peak = max(peak, open_now)
    return peak


def ci_queue_measure(runs, jobs_by_run, now, hours=24, gate_names=(), docs_only=()):
    """The counts of the window: per run the queue wait (run created to first job started; an unstarted run waits until `now`), the run time and the jobs
    by name; the job-minutes by workflow; the peak of jobs queued at once and the observed ceiling of jobs running at once; the cut, dedupe and move
    candidates with job-minutes per day. `runs` and `jobs_by_run` are the Actions API objects (`created_at`, `started_at`, `completed_at`)."""
    since = now - hours * 3600
    per_run, minutes, queued, running, job_minutes = [], {}, [], [], {}
    seen_heads, repeat_runs, repeat_minutes, move_minutes = set(), 0, 0.0, 0.0
    for run in sorted((r for r in runs if (ci_time(r.get("created_at")) or 0) >= since), key=lambda r: ci_time(r["created_at"])):
        created, jobs = ci_time(run["created_at"]), jobs_by_run.get(run["id"]) or []
        starts = [t for t in (ci_time(j.get("started_at")) for j in jobs) if t is not None]
        first = min(starts) if starts else None
        wait = (first if first is not None else now) - created
        done = bool(jobs) and all(j.get("completed_at") for j in jobs)
        end = max(ci_time(j["completed_at"]) for j in jobs) if done else now
        names = {}
        run_minutes = macos_minutes = 0.0
        for job in jobs:
            names[job["name"]] = names.get(job["name"], 0) + 1
            job_start, job_end = ci_time(job.get("started_at")), ci_time(job.get("completed_at"))
            queued.append((ci_time(job.get("created_at")) or created, job_start))
            if job_start is not None:
                running.append((job_start, job_end))
                spent = ((now if job_end is None else job_end) - job_start) / 60.0
                run_minutes += spent
                job_minutes[job["name"]] = job_minutes.get(job["name"], 0.0) + spent
                if "macos" in job["name"]:
                    macos_minutes += spent
        workflow = run.get("name") or "?"
        minutes[workflow] = minutes.get(workflow, 0.0) + run_minutes
        head = (workflow, run.get("event"), run.get("head_sha"))
        if run.get("event") == "pull_request" and run.get("head_sha"):
            if head in seen_heads:
                repeat_runs += 1
                repeat_minutes += run_minutes
            seen_heads.add(head)
        if run["id"] in docs_only:
            move_minutes += macos_minutes
        per_run.append({"id": run["id"], "workflow": workflow, "event": run.get("event"), "wait_seconds": int(round(wait)),
                        "run_seconds": int(round(end - first)) if first is not None else 0, "jobs": len(jobs), "job_names": names})
    scale = 24.0 / hours
    cut = [{"kind": "cut", "what": name, "job_minutes_per_day": int(round(spent * scale))} for name, spent in sorted(job_minutes.items())
           if name not in gate_names and name not in CI_QUEUE_GATE_FEEDERS]
    cut = [c for c in cut if "${{" not in c["what"] and not c["what"].startswith("matrix.")]   # #2197: a matrix placeholder is never a name
    candidates = cut + [
        {"kind": "dedupe", "what": "%d run(s) on a head that already had a run" % repeat_runs, "job_minutes_per_day": int(round(repeat_minutes * scale))},
        {"kind": "move", "what": "macOS legs of %d run(s) whose change touches no platform path" % len(set(docs_only)), "job_minutes_per_day": int(round(move_minutes * scale))}]
    return {"window_hours": hours, "runs": per_run, "job_minutes_by_workflow": {k: int(round(v)) for k, v in sorted(minutes.items())},
            "peak_queued": ci_peak(queued, now), "observed_ceiling": ci_peak(running, now), "published_limit": "not readable by a lane",
            "repeat_runs": repeat_runs, "draft_push_runs": sum(1 for r in runs if r.get("draft") is True), "candidates": candidates}


def ci_queue_lines(report):
    out = ["%-12s %-18s %-14s %8s %8s %5s" % ("run", "workflow", "event", "wait s", "run s", "jobs")]
    for run in report["runs"]:
        out.append("%-12s %-18s %-14s %8d %8d %5d" % (run["id"], run["workflow"], run["event"], run["wait_seconds"], run["run_seconds"], run["jobs"]))
        out.extend("    %s x %d" % (name, count) for name, count in sorted(run["job_names"].items()))
    out.append("job-minutes by workflow (%dh window):" % report["window_hours"])
    out.extend("    %s = %d" % (name, value) for name, value in report["job_minutes_by_workflow"].items())
    out.append("peak queued = %d" % report["peak_queued"])
    out.append('runner limit: "observed" ceiling of %d concurrent jobs; published limit: "%s"' % (report["observed_ceiling"], report["published_limit"]))
    out.append("repeat runs on one head: %d; draft push runs: %d" % (report["repeat_runs"], report["draft_push_runs"]))
    out.append("candidates (job-minutes per day):")
    out.extend("    %s: %s = %d" % (c["kind"], c["what"], c["job_minutes_per_day"]) for c in report["candidates"])
    return out


def ci_queue_platform_paths(path):
    """The globs of a macos-platform-paths.txt file (`*` crosses a `/`); [] when the file cannot be read (then no run is a `move` candidate)."""
    try:
        text = Path(path).read_text()
    except (OSError, UnicodeError):
        return []
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def ci_queue_workflow_jobs(directory):
    """The job names the workflow files in `directory` give their checks, a literal matrix list (`key: [1, 2]`) expanded one name per value (#2197: a gate
    reads them by name). A name that stays a `${{ ... }}` placeholder (a matrix built at run time) is not returned. [] when the files cannot be read."""
    names = []
    for path in sorted(Path(directory).glob("*.yml")):
        try:
            lines = path.read_text().splitlines()
        except (OSError, UnicodeError):
            continue
        jobs, current, in_jobs = [], None, False
        for line in lines:
            if re.match(r"jobs:\s*$", line):
                in_jobs = True
            elif in_jobs and re.match(r"  [\w-]+:\s*$", line):
                current = {"id": line.strip()[:-1], "name": None, "matrix": {}}
                jobs.append(current)
            elif in_jobs and current is not None:
                found = re.match(r"    name:\s*(.+?)\s*$", line)
                lists = re.match(r"        (\w+):\s*\[(.*)\]\s*$", line)
                if found:
                    current["name"] = found.group(1).strip("\"'")
                elif lists:
                    current["matrix"][lists.group(1)] = [v.strip().strip("\"'") for v in lists.group(2).split(",") if v.strip()]
        for item in jobs:
            expanded = [item["name"] or item["id"]]
            for key, values in item["matrix"].items():
                expanded = [n.replace("${{ matrix.%s }}" % key, v) for n in expanded for v in values] if any("${{ matrix.%s }}" % key in n for n in expanded) else expanded
            names.extend(n for n in expanded if "${{" not in n)
    return tuple(names)
