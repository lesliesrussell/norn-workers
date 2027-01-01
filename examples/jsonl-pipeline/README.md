# Supervised JSON Lines

The host reads a batch no larger than the pool width, submits one record
per slot, and emits one result per input line in input order. It waits
for that batch before reading the next one. A slow record therefore
limits admission and can delay the output of later records in its batch.
Replies reach stdout before stdin closes when a complete batch is ready.

At startup and after replacement, the host verifies the request ID
`json-object/v1` and reply ID `field-count/v1` before sending records.
The worker parses each input with Norn Formats. For a JSON object it
returns a JSON object containing the number of fields. Invalid JSON and
valid JSON of the wrong shape produce distinct typed responses. LF
delimits input. Lines over 65,536 bytes stop the example with an input
error; embedded raw NUL bytes produce an invalid-frame result.

If a worker crashes or times out, the host reports an error for that
record and asks the supervisor to restore the slot. This CLI uses
immediate recovery and defaults to one restart attempt per slot. Once a
slot exhausts its budget, the host emits `restart-exhausted` and continues
with the surviving slots. It stops if none remain. Interrupted records
are never replayed.

This example requires Workers 0.1.0-dev.5 and Norn Homebrew snapshot
0.3.0.20261231.2 or later. Run these commands from a fresh copy of the
example directory.

```sh
norn add workers:pool --source https://github.com/lesliesrussell/norn-workers.git --version 0.1.0-dev.5
norn add workers:messages --source https://github.com/lesliesrussell/norn-workers.git --version 0.1.0-dev.5
norn add workers:supervisor --source https://github.com/lesliesrussell/norn-workers.git --version 0.1.0-dev.5
norn add workers:schemas --source https://github.com/lesliesrussell/norn-workers.git --version 0.1.0-dev.5
norn add formats:json --source https://github.com/lesliesrussell/norn-formats.git --version 0.1.0-dev.3
norn add formats:jsonl --source https://github.com/lesliesrussell/norn-formats.git --version 0.1.0-dev.3
nornc src/worker.norn -o worker
nornc src/main.norn -o main
printf '%s\n' '{"name":"Norn"}' '{} ' | ./main ./worker 2 5000
python3 check.py
```

After the executable path, pass the worker count (one or two), the
receive deadline in milliseconds, and optionally a per-slot restart limit. The test uses
an ordinary stdout pipe and a controlled slow and crashing worker.
