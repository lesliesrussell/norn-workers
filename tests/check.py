"""Vendor Norn Workers and test it from an independent project."""
import argparse
import errno
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/src"
VERSION = "0.1.0-dev.5"

MANAGED = """
(import workers:process :as workers)
(declaim (ftype (function (fixnum fixnum) fixnum) step))
(defun step (state input)
  (let* ((owned (integer-to-string input)))
    (+ state (length owned))))
(workers:serve #'step)
"""

PULL = """
(import workers:process :as workers)
(declaim (ftype (function ((mut (array-of fixnum))) fixnum :fails data-error) loop))
(defun loop ((mut buffer))
  (if (try (workers:request-end-p)) 0
      (let* ((job (try (workers:read-request))))
        (setf (aref buffer 0) (+ (aref buffer 0) (workers:job-input job)))
        (workers:respond (+ (workers:job-state job) (aref buffer 0)))
        (try (loop (mut buffer))))))
(workers:ready)
(let* ((buffer (make-array 1 :element-type 'fixnum)))
  (try (loop (mut buffer)))
  0)
"""

PULL_HOST = """
(import workers:process :as workers)
(let* ((worker (try (workers:start (first (command-line-arguments)) 10))))
  (prin1 (try (workers:call worker 2))) (terpri)
  (prin1 (try (workers:call worker -5))) (terpri)
  (try (workers:close worker)))
"""

SUPERVISION = """
(import workers:process :as workers)
(declaim
  (ftype (function (workers:worker fixnum) fixnum :fails io-error) wait-exit)
  (ftype (function (workers:worker) fixnum :fails io-error) running-code))
(defun running-code (worker)
  (match (try (workers:status worker)) ((workers:running) 1) (_ 0)))
(defun wait-exit (worker attempts)
  (if (= attempts 0) (error 'worker-did-not-exit)
      (match (try (workers:status worker))
        ((workers:running) (try (wait-exit worker (- attempts 1))))
        ((workers:exited (var code)) code)
        ((workers:signaled (var signal)) (- signal)))))
(let* ((args (command-line-arguments))
       (ended (try (workers:start (first args) 0)))
       (killed (try (workers:start (second args) 0)))
       (slow (try (workers:start (third args) 0)))
       (limited (try (workers:start (third args) 0)))
       (healthy (try (workers:start (first (rest (rest (rest args)))) 0))))
  (try (workers:send ended 0))
  (prin1 (try (wait-exit ended 1000000))) (terpri)
  (prin1 (try (wait-exit ended 1))) (terpri)
  (prin1 (try (workers:receive ended))) (terpri)
  (try (workers:replace ended (first (rest (rest (rest args))))))
  (prin1 (try (workers:call ended 2))) (terpri)
  (try (workers:close ended))
  (try (workers:send killed 0))
  (prin1 (try (wait-exit killed 1000000))) (terpri)
  (try (workers:close killed))
  (try (workers:send slow 0))
  (prin1 (match (try (workers:status slow))
           ((workers:running) 1) (_ 0))) (terpri)
  (try (workers:cancel slow))
  (prin1 (handle (workers:receive slow)
           ((io-failure _ (var code)) code))) (terpri)
  (try (workers:send limited 0))
  (prin1 (handle (workers:receive-within limited 0)
           ((io-failure _ (var code)) code))) (terpri)
  (prin1 (handle (workers:receive-within limited 40)
           ((io-failure _ (var code)) code))) (terpri)
  (prin1 (handle (running-code limited)
           ((io-failure _ (var code)) code))) (terpri)
  (try (workers:send healthy 3))
  (prin1 (try (workers:receive-within healthy 5000))) (terpri)
  (try (workers:close healthy)))
"""

SUPERVISOR = """
(import workers:pool :as pool)
(import workers:supervisor :as supervisor)
(declaim
  (ftype (function (supervisor:recovery) fixnum) result-code)
  (ftype (function (supervisor:policy) fixnum :fails supervisor:supervisor-error) open-too-wide))
(defun open-too-wide (settings)
  (let* ((slots (try (supervisor:open settings 3 10))))
    (pool:close (mut slots))
    0))
(defun result-code (result)
  (match result
    ((supervisor:waiting (var until)) until)
    ((supervisor:restarted (var used)) used)
    ((supervisor:exhausted (var used)) (- used))))
(let* ((executable (first (command-line-arguments)))
       (settings (try (supervisor:configure executable 2 1 20 100)))
       (slots (try (supervisor:open settings 2 10)))
       (state (supervisor:restart-state slots))
       (failed (try (pool:submit (mut slots) 9223372036854775807)))
       (peer (try (pool:submit (mut slots) 3))))
  (prin1 (handle (open-too-wide (try (supervisor:configure "/missing-worker" 2 1 20 100)))
           ((supervisor:invalid-width (var width)) width)
           (_ (error 'expected-width-rejection)))) (terpri)
  (handle (pool:collect (mut slots) failed 5000)
    ((pool:worker-io _ _) 0)
    (_ (error 'expected-worker-exit)))
  (prin1 (result-code (try (supervisor:recover (mut slots) (mut state) settings failed 100)))) (terpri)
  (prin1 (try (pool:collect (mut slots) peer 5000))) (terpri)
  (prin1 (result-code (try (supervisor:recover (mut slots) (mut state) settings failed 119)))) (terpri)
  (prin1 (result-code (try (supervisor:recover (mut slots) (mut state) settings failed 120)))) (terpri)
  (let* ((again (try (pool:submit (mut slots) 9223372036854775807))))
    (handle (pool:collect (mut slots) again 5000)
      ((pool:worker-io _ _) 0)
      (_ (error 'expected-worker-exit)))
    (prin1 (result-code (try (supervisor:recover (mut slots) (mut state) settings again 140)))) (terpri))
  (let* ((index (try (pool:submit (mut slots) 4))))
    (prin1 (try (pool:collect (mut slots) index 5000))) (terpri))
  (pool:close (mut slots))
  0)
"""

POOL_START = """
(import workers:pool :as pool)
(declaim (ftype (function (string) fixnum :fails pool:pool-error) check-start))
(defun check-start (executable)
  (let* ((slots (try (pool:open executable 2 0))))
    (pool:close (mut slots))
    0))
(prin1 (handle (check-start (first (command-line-arguments)))
         ((pool:worker-io (var index) _) index)
         (_ (error 'unexpected-pool-error))))
(terpri)
"""

POOL = """
(import workers:pool :as pool)
(let* ((args (command-line-arguments))
       (executable (first args))
       (slots (try (pool:open executable 2 10)))
       (a (try (pool:submit (mut slots) 2)))
       (b (try (pool:submit (mut slots) 3))))
  (prin1 (handle (pool:submit (mut slots) 100)
           ((pool:full) -1)
           (_ (error 'unexpected-pool-error)))) (terpri)
  (prin1 (try (pool:collect (mut slots) b 5000))) (terpri)
  (prin1 (try (pool:collect (mut slots) a 5000))) (terpri)
  (let* ((failed (try (pool:submit (mut slots) 9223372036854775807)))
         (healthy (try (pool:submit (mut slots) 4))))
    (prin1 (handle (pool:collect (mut slots) failed 5000)
             ((pool:worker-io (var index) _) index)
             (_ (error 'unexpected-pool-error)))) (terpri)
    (prin1 (try (pool:collect (mut slots) healthy 5000))) (terpri)
    (prin1 (handle (pool:restart (mut slots) failed "/usr/bin/true")
             ((pool:worker-io (var index) _) index)
             (_ (error 'unexpected-pool-error)))) (terpri)
    (try (pool:restart (mut slots) failed executable))
    (let* ((index (try (pool:submit (mut slots) 7))))
      (prin1 (try (pool:collect (mut slots) index 5000))) (terpri)))
  (let* ((index (try (pool:submit (mut slots) 100))))
    (try (pool:cancel (mut slots) index))
    (try (pool:restart (mut slots) index executable))
    (let* ((reused (try (pool:submit (mut slots) 1))))
      (prin1 (try (pool:collect (mut slots) reused 5000))) (terpri)))
  (try (pool:cancel (mut slots) a))
  (try (pool:restart (mut slots) a (second args)))
  (let* ((slow (try (pool:submit (mut slots) 0)))
         (healthy (try (pool:submit (mut slots) 1))))
    (prin1 (handle (pool:collect (mut slots) slow 40)
             ((pool:worker-io _ (io-failure _ (var code))) code)
             (_ (error 'unexpected-pool-error)))) (terpri)
    (prin1 (try (pool:collect (mut slots) healthy 5000))) (terpri))
  (pool:close (mut slots))
  0)
"""

HOST = """
(import workers:process :as workers)
(let* ((args (command-line-arguments))
       (a (try (workers:start (first args) 0)))
       (b (try (workers:start (third args) -9))))
  (try (workers:send a 2))
  (try (workers:send b 123456789))
  (prin1 (handle (workers:replace a (second args))
           ((io-failure _ (var code)) code)))
  (terpri)
  (prin1 (try (workers:receive a)))
  (terpri)
  (prin1 (try (workers:receive b)))
  (terpri)
  (try (workers:send b 123456789))
  (prin1 (try (workers:replace a (second args))))
  (terpri)
  (prin1 (try (workers:call a 3)))
  (terpri)
  (prin1 (try (workers:receive b)))
  (terpri)
  (handle (workers:replace a "/usr/bin/true")
    ((io-failure _ _) 0))
  (prin1 (try (workers:call a 1)))
  (terpri)
  (handle (workers:call a 9223372036854775807)
    ((io-failure _ _) 0))
  (prin1 (handle (workers:send a 1)
           ((io-failure _ (var code)) code)))
  (terpri)
  (prin1 (try (workers:call b 123456789)))
  (terpri)
  (try (workers:close b)))
"""


def run(*args, **kwargs):
    result = subprocess.run(args, capture_output=True, text=True, timeout=30, **kwargs)
    assert result.returncode == 0, (args, result.returncode, result.stderr)
    return result


def check(directory, norn, compiler, source):
    upstream = directory / "upstream"
    run("git", "clone", "--quiet", "--no-local", source, upstream)
    directory = directory / "consumer"
    directory.mkdir()
    (directory / "norn.project").write_text("(project workers-test)\n")
    installed = run(norn, "add", "workers:process", "--source", upstream,
                    "--version", VERSION, cwd=directory)
    assert "(import workers:process :as process)" in installed.stdout, installed
    run(norn, "add", "workers:pool", "--source", upstream, "--version", VERSION, cwd=directory)
    run(norn, "add", "workers:supervisor", "--source", upstream, "--version", VERSION, cwd=directory)
    lock = (directory / "norn.lock").read_text()
    assert '0.1.0-dev.5' in lock and "workers" in lock, lock
    upstream.rename(upstream.with_name("upstream-unavailable"))
    src = directory / "src"
    src.mkdir()
    outputs = {}
    for name, source in {
        "worker": (EXAMPLE / "worker.norn").read_text(),
        "replacement": (EXAMPLE / "replacement.norn").read_text(),
        "example": (EXAMPLE / "main.norn").read_text(),
        "managed": MANAGED,
        "host": HOST,
        "pull": PULL,
        "pull-host": PULL_HOST,
        "supervision": SUPERVISION,
        "pool": POOL,
        "pool-start": POOL_START,
        "supervisor": SUPERVISOR,
    }.items():
        source_file = src / f"{name}.norn"
        source_file.write_text(source)
        outputs[name] = directory / name
        run(compiler, source_file, "-o", outputs[name], input="", cwd=directory)
    assert run(outputs["example"], outputs["worker"], outputs["replacement"]).stdout == "2\n32\n"
    result = run(outputs["host"], outputs["worker"], outputs["replacement"], outputs["managed"])
    expected = [errno.EBUSY, 2, 0, 2, 32, 9, 42, errno.ESRCH, 18]
    assert list(map(int, result.stdout.splitlines())) == expected, result
    assert "overflow" in result.stderr, result
    assert run(outputs["pull-host"], outputs["pull"]).stdout == "12\n9\n"
    fixtures = []
    for name, command in [
        ("exit-worker", "printf '42\\n'; exit 7"),
        ("signal-worker", "kill -TERM $$"),
        ("slow-worker", "exec /bin/sleep 30"),
    ]:
        path = directory / name
        path.write_text("#!/bin/sh\n" + "printf 'NORN-WORKER-1\\n'\n"
                        + "read -r state input\n" + command + "\n")
        path.chmod(0o755)
        fixtures.append(path)
    started = time.monotonic()
    result = run(outputs["supervision"], *fixtures, outputs["worker"])
    assert time.monotonic() - started < 4, "custom deadline exceeded the test budget"
    expected = [7, 7, 42, 44, -15, 1, errno.ESRCH, errno.EINVAL,
                errno.ETIMEDOUT, errno.ESRCH, 3]
    assert list(map(int, result.stdout.splitlines())) == expected, result
    result = run(outputs["pool"], outputs["worker"], fixtures[-1])
    assert list(map(int, result.stdout.splitlines())) == [
        -1, 13, 12, 0, 17, 0, 19, 20, errno.ETIMEDOUT, 18
    ], result
    partial = directory / "partial-start"
    partial.write_text("""#!/bin/sh
if ! mkdir first-worker 2>/dev/null; then exit 7; fi
printf 'NORN-WORKER-1\\n'
while read -r state input; do :; done
touch first-worker/closed
""")
    partial.chmod(0o755)
    assert run(outputs["pool-start"], partial, cwd=directory).stdout == "1\n"
    assert (directory / "first-worker/closed").is_file()
    assert run(outputs["supervisor"], outputs["worker"]).stdout == "3\n120\n13\n120\n1\n-1\n17\n"
    print("Supervisor deadlines, restart budget, peer availability, and no replay passed.")
    print("Pool admission, collection order, timeout isolation, restart, and startup rollback passed.")
    print("Worker status, buffered reply after exit, replacement, cancellation, and deadlines passed.")
    print("norn add vendored workers:process. Offline build, concurrent requests, replacement, and failure isolation passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--norn", default="norn")
    parser.add_argument("--nornc", default="nornc")
    parser.add_argument("--source", help="test an existing tagged Git source")
    args = parser.parse_args()
    norn = str(Path(args.norn).resolve()) if os.sep in args.norn else args.norn
    nornc = str(Path(args.nornc).resolve()) if os.sep in args.nornc else args.nornc
    with tempfile.TemporaryDirectory(prefix="norn-workers-test-", dir="/tmp") as temporary:
        directory = Path(temporary).resolve()
        source = args.source
        if source is None:
            fixture = directory / "fixture"
            shutil.copytree(ROOT / "libraries", fixture / "libraries")
            shutil.copy2(ROOT / "norn.project", fixture / "norn.project")
            run("git", "init", "-q", cwd=fixture)
            run("git", "add", ".", cwd=fixture)
            run("git", "-c", "user.name=Workers test", "-c",
                "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                "commit", "-qm", "Worker fixture", cwd=fixture)
            run("git", "-c", "tag.gpgsign=false", "tag", f"v{VERSION}", cwd=fixture)
            source = str(fixture)
        check(directory, norn, nornc, source)
