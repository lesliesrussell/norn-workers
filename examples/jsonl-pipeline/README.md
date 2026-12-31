# Supervised JSON Lines

The host reads a batch no larger than the pool width, submits one record
per slot, and emits one result per input line in input order. It waits
for that batch before reading the next one. A slow record therefore
limits admission and can delay the output of later records in its batch.
Replies reach stdout before stdin closes when a complete batch is ready.

The worker parses each input with Norn Formats. For a JSON object it
returns a JSON object containing the number of fields. Invalid JSON and
valid JSON of the wrong shape produce distinct typed responses. LF
delimits input. Lines over 65,536 bytes stop the example with an input
error; embedded raw NUL bytes produce an invalid-frame result.

If a worker crashes or times out, the host emits one error for that
record and starts a replacement. The pool keeps the unaffected workers
running. The host never replays an interrupted record. Failure to start
a replacement stops the pipeline.

This example requires Norn Workers 0.1.0-dev.3 and the Norn Homebrew
snapshot 0.3.0.20261231.2 or later. Run the commands from a fresh copy
of this example directory.

```sh
norn add workers:pool --source https://github.com/lesliesrussell/norn-workers.git --version 0.1.0-dev.3
norn add workers:messages --source https://github.com/lesliesrussell/norn-workers.git --version 0.1.0-dev.3
norn add formats:json --source https://github.com/lesliesrussell/norn-formats.git --version 0.1.0-dev.3
norn add formats:jsonl --source https://github.com/lesliesrussell/norn-formats.git --version 0.1.0-dev.3
nornc src/worker.norn -o worker
nornc src/main.norn -o main
printf '%s\n' '{"name":"Norn"}' '{} ' | ./main ./worker 2 5000
python3 check.py
```

The final two arguments are worker count and the deadline in milliseconds
for each receive, measured from the start of the receive. The test uses
an ordinary stdout pipe and a controlled slow and crashing worker.
