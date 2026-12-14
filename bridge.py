"""Local, cooperative agent handoff. Requires a trusted POSIX directory."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

keys = ("task_id", "run_id", "member", "work_item_id")
TIMEOUT = 600


def iso(now):
    return dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat()


def timestamp(value):
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("timestamp requires timezone")
    return int(parsed.timestamp())


def emit(outbox, now, kind, member, episode, evidence):
    identity = [kind, *(member[key] for key in keys), episode]
    event_id = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    event = {
        "id": event_id,
        "version": 1,
        "kind": kind,
        "created_at": now,
        "owner": member["member"],
        **{key: member[key] for key in keys},
        "evidence": evidence,
    }
    outbox.mkdir(parents=True, exist_ok=True)
    target = outbox / f"{event_id}.json"
    fd, temporary = tempfile.mkstemp(dir=outbox, prefix=".event-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(event, stream, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            pass
    finally:
        os.unlink(temporary)
    return event_id


def anchor(row, now):
    start = timestamp(row["started_at"])
    last = timestamp(row["last_progress_at"])
    if not start <= last <= now:
        raise ValueError("inconsistent clock or progress")
    return last


def save(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".registry-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def run(root, action, task=None, member=None, attempt=None, text=None, *, now=None):
    """Serialize local writers. A new attempt invalidates previous receipts."""
    root = Path(root)
    if action == "init":
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        save(root / "watch-registry.json", {"version": 2, "members": []})
        return
    path = root / "watch-registry.json"
    if not path.is_file():
        raise ValueError("initialize a new workspace first")
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = int(time.time()) if now is None else now
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] != 2 or not isinstance(data["members"], list):
            raise ValueError("expected registry v2")
        rows = data["members"]
        if action == "list":
            return rows
        if action == "check":
            events = []
            for row in rows:
                if row["status"] != "active":
                    continue
                last = anchor(row, now)
                if now - last >= TIMEOUT:
                    events.append(emit(root / "outbox", now, "stall", row, last,
                                       {"elapsed_seconds": now - last}))
            return events
        for name in (task, member):
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name or ""):
                raise ValueError("invalid identifier")
        matches = [r for r in rows if r["task_id"] == task]
        if action == "submit":
            if matches or not text or not text.strip():
                raise ValueError("duplicate task or empty brief")
            row = dict(task_id=task, work_item_id=task, run_id=1, member=member,
                       status="queued", brief=text, history=[])
            rows.append(row)
        else:
            if len(matches) != 1 or matches[0]["run_id"] != attempt:
                raise ValueError("unknown task or stale attempt")
            row = matches[0]
            status = row["status"]
            if action == "retry":
                if status != "failed" and not (
                    status == "active" and now - anchor(row, now) >= TIMEOUT
                ):
                    raise ValueError("task not eligible for recovery")
                row.update(member=member, run_id=attempt + 1, status="queued")
                for field in ("started_at", "last_progress_at", "result"):
                    row.pop(field, None)
            else:
                transitions = {
                    "claim": ("queued", "active"),
                    "beat": ("active", "active"),
                    "finish": ("active", "review"),
                    "fail": ("active", "failed"),
                    "accept": ("review", "done"),
                    "reject": ("review", "failed"),
                }
                expected, new = transitions[action]
                if row["member"] != member or status != expected:
                    raise ValueError("wrong owner or state")
                if status == "active":
                    anchor(row, now)
                if action == "claim":
                    row["started_at"] = iso(now)
                if new == "active":
                    row["last_progress_at"] = iso(now)
                if action in ("finish", "fail", "reject"):
                    if not text or not text.strip():
                        raise ValueError("receipt required")
                    row["result"] = text
                row["status"] = new
        if action != "beat":
            row["history"].append(dict(action=action, at=iso(now), member=member,
                                       run_id=row["run_id"], note=text))
        save(path, data)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in "init list check submit claim beat finish fail accept reject retry".split():
        sub = commands.add_parser(action)
        if action in ("init", "list", "check"):
            continue
        sub.add_argument("task")
        sub.add_argument("member", help="new assignee for retry, otherwise current owner")
        if action != "submit":
            sub.add_argument("attempt", type=int)
        if action in ("submit", "finish", "fail", "reject"):
            sub.add_argument("text")
    try:
        print(json.dumps(run(**vars(parser.parse_args())), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
