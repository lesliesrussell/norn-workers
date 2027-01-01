# Norn Workers

`workers:process` is a Norn package for running native worker executables in
separate processes. Each worker has its own runtime and heap. Application
code starts workers, sends requests, receives results, and closes workers
through the imported library.

See the [worker roadmap](ROADMAP.md) for planned message, supervision, and execution features.

## Install

Install the [Homebrew Norn formula](https://github.com/lesliesrussell/homebrew-norn)
and use snapshot `0.3.0.20261231` or later. It includes the matching
compiler and runtime with process-worker support. For Workers
0.1.0-dev.5, use snapshot 0.3.0.20261231.2 or later.

```sh
brew tap lesliesrussell/norn
brew install lesliesrussell/norn/norn
```

In an existing Norn project, run:

```sh
norn add workers:process \
  --source https://github.com/lesliesrussell/norn-workers.git \
  --version 0.1.0-dev.5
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

## Supervise a worker

Workers `0.1.0-dev.3` requires a Norn runtime with
worker supervision support.

- `(workers:status worker)` checks the child without waiting. Match its
  `worker-status` value against `(workers:running)`,
  `(workers:exited (var code))`, or `(workers:signaled (var signal))`.
  A complete reply already in the socket is still available through
  `receive` after exit.
- `(workers:receive-within worker milliseconds)` waits for the pending
  reply with a timeout measured from the call. The timeout must be an
  integer from 1 through 2147483647. On timeout, it stops the child and
  invalidates the handle with an `ETIMEDOUT` I/O error. Use plain
  `receive` for the default five-second timeout.
- `(workers:cancel worker)` kills and reaps the direct child, discards
  any pending or buffered reply, and invalidates the handle. It does not
  supervise descendants.

After observing an exit, the host can close the handle or replace the
child once any pending reply has been received. Replacement preserves the
last state accepted by the host. If a pending receive fails, the handle
is removed and the host can start a fresh child with its last known state.
The library allows one pending request per worker. It performs no automatic
retries. A timeout or cancellation gives no guarantee about side effects
that may have happened before the child stopped.

## Bounded worker pools

Workers 0.1.0-dev.3 also exports `workers:pool`. A pool has a fixed
number of slots and admits one outstanding request per live worker. It
has no waiting queue. If every slot is busy or stopped, `submit` returns
the typed `full` error immediately, so the producer can collect a reply
before reading more input.

```lisp
(import workers:pool :as pool)

(let* ((slots (try (pool:open "./worker" 2 0)))
       (a (try (pool:submit (mut slots) 20)))
       (b (try (pool:submit (mut slots) 22))))
  (prin1 (try (pool:collect (mut slots) a 5000))) (terpri)
  (prin1 (try (pool:collect (mut slots) b 5000))) (terpri)
  (pool:close (mut slots))
  0)
```

`open` takes the worker executable, pool width, and initial fixnum state
for each worker. If startup fails partway through, it closes workers it
already started. Keep the returned array as pool storage and access its
entries through the pool API.

`submit` returns a slot index. Keep that index until you collect or
cancel the job. The host controls result order by choosing which index
to collect. `collect` waits on that slot for the specified number of
milliseconds. A timeout or broken connection stops the slot and reports
`worker-io` with the slot index and underlying I/O error. Other slots
remain available.

`cancel` stops a particular slot. `restart` takes a stopped slot index
and an executable, then starts it with the last state the host accepted
for that slot. The original request is never replayed automatically.
`close` closes all remaining workers and discards outstanding replies.

## Bounded text messages

`workers:messages` adds line-framed text in 0.1.0-dev.3. Use
`pool:submit-message` and `pool:collect-message` with the same pool slots,
deadline, cancellation and restart operations. Keep text and fixnum
requests on workers that implement the corresponding protocol. Text
messages leave a slot's fixnum state unchanged. Include any application
state in the message when the worker needs it.

A frame has at most 65,536 bytes excluding the newline delimiter. Raw NUL
and LF bytes are rejected. JSON can carry these characters as escapes.
One byte of a reply frame identifies the response, leaving at most
65,535 bytes for the body.

A worker uses `messages:serve` with a callback from `string` to
`messages:response`. It can return `make-reply`,
`make-application-error`, or `make-malformed-request`, each with a
string body. The host also sees `malformed-reply` if the peer sends an
unknown or missing response tag. Socket errors and deadlines continue to
use the pool's typed `worker-io` error. An application that needs strings,
records or lists can use its own codec on both sides. The
[JSON Lines example](examples/jsonl-pipeline) uses Norn Formats and a
typed JSON value at the worker boundary.

## Restart policies

`workers:supervisor` provides restart policies in Workers 0.1.0-dev.4. Configure
an executable, maximum worker count, per-slot attempt budget, initial
delay, and maximum delay with `supervisor:configure`. Use
`supervisor:open` to reject an oversized pool before spawning children.
The cap is per pool. Recovery starts one replacement synchronously in a
stopped slot whose previous direct child has been reaped. Allocate the counters and deadlines once with
`supervisor:restart-state`. After the pool reports a failed slot, keep the
failed job result and call `supervisor:recover` with that slot and a
monotonic millisecond timestamp from the application.

The result reports `waiting` with an absolute deadline, `restarted` with
the number of attempts used, or `exhausted` with the final count. The
caller can drain healthy slots before calling again at the deadline.
There is at most one startup attempt per call. A successful startup does
not reset the slot's lifetime attempt budget. The policy does not submit
or replay a job. The arrays returned by the pool and supervisor are
owned storage and should be accessed through their respective APIs.

## Schema compatibility at startup

In Workers 0.1.0-dev.5, a text worker can use
`messages:serve-checked` with a request schema ID, reply schema ID, and
handler. The host calls `schemas:verify` on each idle slot before
submitting application messages, including after replacement. Both IDs
must match exactly. A mismatch stops the incompatible slot and returns
a typed error. The handshake compares versioned IDs. The application
codec remains responsible for validating individual messages.
