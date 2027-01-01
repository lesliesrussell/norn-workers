# Norn Workers roadmap

Build reliable native Norn applications out of isolated workers. Keep
ahead-of-time compilation and make the worker library useful for ordinary
application code.

Today, `workers:process` runs each native worker in a separate OS process.
Each worker has its own heap and runtime. The package supports signed
64-bit integer requests and state, one outstanding request per worker,
failure isolation, and worker replacement that preserves integer state.
See the [current API](README.md#use-it-from-an-application).

## 1. Typed messages

Workers 0.1.0-dev.3 supports bounded text frames and typed response
variants. The JSON Lines example exchanges records encoded as JSON.
The development package checks versioned request and reply schema IDs
before accepting work. A future codec API can derive those IDs from
record and list schema declarations.

## 2. Supervision and bounded work

The worker package exposes exit status, cancellation, and receive deadlines.
Each worker has one outstanding request. Applications decide whether to
retry or restart, since an interrupted job may already have had side
effects. The pool now exposes fixed-width admission, immediate backpressure,
and explicit per-slot restart from the last accepted state. There is no
internal waiting queue. The streaming example exercises these semantics with a producer that
reads at most one batch ahead. The development supervisor schedules
per-slot restarts with a capped delay and a lifetime attempt budget.

## 3. State and replacement

Extend the existing integer-state replacement to typed state. Define how
workers identify a state schema and how an application migrates state when
the schema changes. Keep the current worker available until the replacement
accepts the migrated state and signals readiness. Expose a failed migration
as a typed error so the application can decide how to recover.

## First application milestone

The [supervised JSON Lines example](examples/jsonl-pipeline) uses
[Norn Formats](https://github.com/lesliesrussell/norn-formats). The host
processes bounded batches and writes replies in input order. Tests hold
one worker, crash another, and verify that its peer continues, the host
restarts the failed slot, and the interrupted record is never replayed.

## Long-term execution model

Ship ahead-of-time native programs with process workers. Keep bytecode as
a prototype. Revisit it when a workload needs portable executable artifacts,
an embedding environment without native compilation, or dynamic loading
with a startup budget native builds cannot meet. Measure worker startup time, memory per worker,
and message throughput with the streaming pipeline. If those costs limit the
workloads Norn should support, add an in-process backend with a scheduler
and isolated heaps behind the same worker API. Evaluate bytecode and
native execution separately from the scheduling decision.
