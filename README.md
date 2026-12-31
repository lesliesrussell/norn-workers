# Norn Workers

`workers:process` is a Norn package for running native worker executables in
separate processes. Each worker has its own runtime and heap. Application
code starts workers, sends requests, receives results, and closes workers
through the imported library.

## Install

Install the [Homebrew Norn formula](https://github.com/lesliesrussell/homebrew-norn)
and use snapshot `0.3.0.20261231` or later. It includes the matching
compiler and runtime with process-worker support.

```sh
brew tap lesliesrussell/norn
brew install lesliesrussell/norn/norn
```

In an existing Norn project, run:

```sh
norn add workers:process \
  --source https://github.com/lesliesrussell/norn-workers.git \
  --version 0.1.0-dev.1
```

The command vendors the package and pins the selected commit in `norn.lock`.
Commit the resulting manifest, lockfile, and vendored dependency for offline
builds.

## Write a worker

```lisp
(import workers:process :as workers)

(declaim (ftype (function (fixnum fixnum) fixnum) step))
(defun step (state input) (+ state input))

(workers:serve #'step)
```

A worker is an ordinary Norn executable. Compile it with `nornc`. Its
handler takes the previous state and a request, and returns the next
state. The protocol uses standard input and output, so worker handlers
should reserve stdout for the library.

## Use it from an application

```lisp
(import workers:process :as workers)

(let* ((counter (try (workers:start "./counter-worker" 0))))
  (prin1 (try (workers:call counter 42)))
  (terpri)
  (try (workers:close counter)))
```

| Function | Behavior |
| --- | --- |
| `(workers:start executable initial-state)` | Start a worker, wait for readiness, and return an opaque `worker` handle. |
| `(workers:send worker input)` | Send a request. Send to several workers before receiving to let them work concurrently. |
| `(workers:receive worker)` | Receive the pending result and save it as the worker's current state. |
| `(workers:call worker input)` | Send and receive in one call. |
| `(workers:replace worker executable)` | Start a replacement, preserve the existing state, and stop the old process once the replacement is ready. Returns the preserved state. |
| `(workers:close worker)` | Stop and reap the process. |
| `(workers:serve handler)` | Serve worker requests until the caller closes the connection. |

The host operations return typed `io-error` failures. There can be one
outstanding request per worker. Receive that result before replacing the
worker. A replacement that fails to start leaves the current worker
available. A worker failure while handling a request invalidates its handle;
other workers remain available. The runtime waits up to five seconds for a
greeting or reply.

Requests and state use signed 64-bit integers in this preview. Workers can
use Norn strings, closures, records, and other managed values locally. The
operating system isolates worker processes, and the paths supplied to
`start` and `replace` should point to trusted executables.

## Run the example and tests

The [example project](examples) includes a host and two workers. From
`examples/`, run the install command above, then:

```sh
nornc src/worker.norn -o worker
nornc src/replacement.norn -o replacement
nornc src/main.norn -o example
./example ./worker ./replacement
```

The example prints `2` and `32`. The replacement receives state `2` and
adds ten times the next input.

The integration test creates a fresh project, vendors the tagged package
with `norn add`, removes the upstream checkout, compiles the example, and
checks concurrent requests, replacement, and worker failure isolation.

```sh
python3 /path/to/norn/tools/run-guarded.py python3 tests/check.py \
  --norn /path/to/norn/tools/norn --nornc /path/to/norn/nornc
```

## Workers that keep owned buffers

Use `serve` for an ordinary callback. For a worker that owns arrays or
files across requests, call `ready` once, allocate resources in a scope
that surrounds the request loop, and pass borrows to that loop.

| Worker-side operation | Result |
| --- | --- |
| `(workers:ready)` | Completes the startup handshake. Call once before receiving work. |
| `(workers:request-end-p)` | Waits for input or EOF. Returns true when the host has closed the stream. |
| `(workers:read-request)` | Reads one request and returns a `workers:job`, with `job-state` and `job-input` fixnum accessors. |
| `(workers:respond next-state)` | Sends one fixnum reply, which becomes the host's state for the next request. |

The reader operations propagate `:fails data-error`. Exit on EOF and send
exactly one reply per request. To configure several workers concurrently,
send each worker a setup request before receiving their setup replies.
See the [NornPy matrix-pool example](https://github.com/lesliesrussell/nornpy/tree/main/examples/matrix-pool).
