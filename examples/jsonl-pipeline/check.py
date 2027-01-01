"""Check a built JSON Lines example, including live backpressure and recovery."""

import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parent
FIXTURE = r"""
import json
import os
from pathlib import Path
import sys
import time

print("NORN-WORKER-1", flush=True)
hello = sys.stdin.readline()
assert hello.rstrip("\n") == "NORN-SCHEMA-1 14:json-object/v1field-count/v1", hello
if Path("incompatible").exists():
    print("!schema-mismatch", flush=True)
else:
    print("+" + hello.rstrip("\n"), flush=True)
for line in sys.stdin:
    job = json.loads(line)["id"]
    with open("seen", "a") as log:
        log.write(f"{job} {os.getpid()}\n")
    if job == "slow":
        until = time.monotonic() + 4
        while not Path("release").exists():
            if time.monotonic() >= until:
                sys.exit(90)
            time.sleep(.01)
    if job in ("crash", "crash-again"):
        sys.exit(12)
    if job == "bad-reply":
        print("bad-tag", flush=True)
    elif job == "bad-body":
        print("+bad-json", flush=True)
    else:
        print("+" + json.dumps({"id": job}), flush=True)
"""


def check_formats():
    # A complete 65,536-byte request exercises the transport's exact limit.
    large = b'{"text":"' + b'a' * (65536 - len(b'{"text":""}')) + b'"}'
    records = b"\n".join([b'{"x":"\xe2\x98\x83","y":"\\u0000"}', b'{broken', b'null',
                           b'{"raw":"\x00"}', large, b'{}']) + b"\n"
    result = subprocess.run([ROOT / "main", ROOT / "worker", "2", "5000"],
                            input=records, capture_output=True, timeout=20, check=True)
    actual = [json.loads(line) for line in result.stdout.splitlines()]
    assert actual == [
        {"fields": 2}, {"error": "invalid-json"}, {"error": "application-error"},
        {"error": "invalid-frame"}, {"fields": 1}, {"fields": 0},
    ], actual


def wait_seen(log, count):
    until = time.monotonic() + 5
    while time.monotonic() < until:
        rows = log.read_text().splitlines() if log.exists() else []
        if len(rows) >= count:
            return rows
        time.sleep(.01)
    raise AssertionError(f"expected {count} worker admissions")


def check_supervision(directory):
    worker = directory / "fixture"
    worker.write_text(f"#!{sys.executable}\n" + FIXTURE)
    worker.chmod(0o755)
    host = subprocess.Popen([ROOT / "main", worker, "2", "5000"], cwd=directory,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output = host.stdout.fileno()
    jobs = ["slow", "peer", "crash", "peer-again", "replacement", "bad-reply", "crash-again", "peer-still", "bad-body"]
    try:
        host.stdin.write(b"".join(json.dumps({"id": j}).encode() + b"\n" for j in jobs))
        host.stdin.flush()
        seen = directory / "seen"
        wait_seen(seen, 2)
        assert not select.select([output], [], [], .15)[0], "ordered output passed the slow record"
        assert {row.split()[0] for row in seen.read_text().splitlines()} == {"slow", "peer"}
        (directory / "release").touch()
        # Keep stdin open until a full batch has already reached stdout.
        assert select.select([output], [], [], 5)[0], "no output before EOF"
        host.stdin.close()
        data = bytearray()
        while select.select([output], [], [], 10)[0]:
            chunk = os.read(output, 4096)
            if not chunk:
                break
            data.extend(chunk)
        assert host.wait(timeout=5) == 0, host.stderr.read()
        actual = [json.loads(line) for line in data.splitlines()]
        assert actual == [
            {"id": "slow"}, {"id": "peer"}, {"error": "worker-lost"},
            {"id": "peer-again"}, {"id": "replacement"}, {"error": "invalid-reply"},
            {"error": "restart-exhausted"}, {"id": "peer-still"},
            {"error": "invalid-reply"},
        ], actual
        admissions = [row.split() for row in seen.read_text().splitlines()]
        assert sorted(job for job, _ in admissions) == sorted(jobs), admissions
        pids = dict(admissions)
        assert pids["peer"] == pids["peer-again"] == pids["peer-still"] == pids["bad-body"], pids
        (directory / "incompatible").touch()
        rejected = subprocess.run([ROOT / "main", worker, "1", "5000"], cwd=directory,
                                  input=b'{"id":"must-not-run"}\n', capture_output=True, timeout=5)
        assert rejected.returncode != 0 and b"mismatch" in rejected.stderr, rejected
        assert seen.read_text().splitlines() == [" ".join(row) for row in admissions]
        assert pids["crash"] != pids["replacement"] == pids["crash-again"], pids
    finally:
        if host.poll() is None:
            host.kill()
            host.wait()
        host.stdin.close()
        host.stderr.close()
        host.stdout.close()


if __name__ == "__main__":
    check_formats()
    with tempfile.TemporaryDirectory(prefix="norn-jsonl-pool-", dir="/tmp") as directory:
        check_supervision(Path(directory))
    print("JSON Lines frames, typed errors, backpressure, ordered output, and crash recovery passed.")
