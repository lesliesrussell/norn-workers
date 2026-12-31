"""Vendor Norn Workers and test it from an independent project."""
import argparse
import errno
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/src"
VERSION = "0.1.0-dev.2"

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
    lock = (directory / "norn.lock").read_text()
    assert '0.1.0-dev.2' in lock and "workers" in lock, lock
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
    print("norn add vendored workers:process. Offline build, concurrent requests, replacement, and failure isolation passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--norn", default="norn")
    parser.add_argument("--nornc", default="nornc")
    parser.add_argument("--source", default=str(ROOT))
    args = parser.parse_args()
    norn = str(Path(args.norn).resolve()) if os.sep in args.norn else args.norn
    nornc = str(Path(args.nornc).resolve()) if os.sep in args.nornc else args.nornc
    with tempfile.TemporaryDirectory(prefix="norn-workers-test-", dir="/tmp") as temporary:
        check(Path(temporary).resolve(), norn, nornc, args.source)
