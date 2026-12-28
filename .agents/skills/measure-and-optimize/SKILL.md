---
name: measure-and-optimize
description: "Use when a numeric performance target is set, a resource budget is exceeded or a performance regression has been measured: build a trustworthy benchmark, profile, apply the cheapest effective remedy and keep only gains that exceed noise."
---

# Measure and Optimize

Conditional skill. Input: a performance objective, or a slowdown handed over by diagnose-and-debug. Output: a measured result against the target. This skill owns performance measurement and the decision to keep or revert an optimization; the code change follows implement-minimal-change and passes verify-and-repair.

No measurement, no change. Without a stated target, budget or measured regression, do not optimize: ask what fast enough means.

## 1. Objective

```
<metric> at <statistic> for <workload> on <environment>: now <baseline>, target <value>
```

- Use the metric the user feels or pays for: latency, throughput, peak memory, start-up, build time, cost.
- For latency, state a percentile.
- The target is the stop condition.

## 2. A benchmark you can trust

Use the benchmark harness recorded in the context brief. If there is none, write the smallest script that runs the workload and prints the metric.

- **Representative:** realistic data sizes and shapes, the real code path end to end. A micro-benchmark is useful only after profiling shows that function dominates. Measure warm and cold separately when both matter.
- **Repeatable:** same machine, optimized build, same data and configuration on both sides. Discard warm-up runs. At least 10 runs for fast cases and 5 for slow ones; report median and spread. Prefer a statistical benchmarking tool to hand-rolled timing.
- **Noise floor:** run the unchanged baseline as two separate batches. Their difference is noise; a later result inside that range is not a result.

Record the baseline with commit, command and environment.

## 3. Profile

| Symptom | Look at |
|---|---|
| High CPU | CPU profile or flame graph: the widest frames |
| Slow but idle CPU | Waiting on queries, network, disk, locks. Count and time each external call |
| Slow database work | Queries per operation, then the plan of the slow ones |
| High or growing memory | Allocation profile, object counts over time, what holds references |
| Good median, bad tail | Traces of the slow cases: collection pauses, contention, cold caches, retries |
| Does not scale out | Contention: shared locks, a single-threaded stage, a saturated pool |
| Slow start-up or build | Time per phase |

Profile the representative workload. Use the profiler to find where and the benchmark to measure how much.

## 4. Estimate

A component taking fraction p of the total can improve the total by at most 1 / (1 - p). Work on the largest contributor. If it cannot reach the target even at zero cost, or the profile is flat, the remedy is a different design: say so.

## 5. Cheapest effective remedy

In order:

1. **Do not do the work:** remove redundant calls, dead computation, over-fetching.
2. **Do it once:** hoist, memoize, cache. A cache needs an invalidation rule and a size bound.
3. **Do it in bulk:** batch queries and requests.
4. **Do less:** a better algorithm or data structure, an index, pagination, streaming.
5. **Do it elsewhere or later:** concurrency, background work, precomputation.
6. **Do it faster:** low-level tuning of the hot path.

Check existing configuration (pool sizes, buffers, runtime flags) early; it is cheap.

## 6. One change, then measure

One optimization at a time, same benchmark, same conditions. Alternate baseline and candidate runs on a noisy machine.

```
E1: <change> - expected <gain> - measured <median, spread> vs <baseline> - keep / revert
```

## 7. Keep or revert

Keep only when all hold:

- The gain is clearly above the noise floor and repeats on a second batch.
- verify-and-repair passes. An optimization that changes results is a bug.
- Nothing else got materially worse: memory, tail latency, start-up, other workloads.
- The gain is worth the added complexity.

Otherwise revert fully and keep the entry in the log.

Never compare across machines, build modes, data sets or cache states, and never report the best run. Removing validation, authorization, error handling or durability for speed needs an explicit decision from the user.

## 8. Stop

Stop when the target is met. Also stop and report after three consecutive attempts within noise, when the remaining profile is flat, or when the next step needs a design change or a behavior trade-off.

## 9. Protect the gain

- A deterministic proxy asserted in a test: queries per operation, allocations, payload size.
- Or a CI benchmark with a tolerance wider than the runner's noise.
- Or a recorded budget with the command that measures it.

Comment non-obvious optimized code with why it is written that way and the measurement that justified it.

## Adds to the change report

```
Performance: <objective> - baseline <median, spread> -> final <median, spread> - target met / not met
Benchmark: <command>, <runs>, <environment>, noise floor <value>
Experiments: E1..n keep / revert | Side effects: <list>
Regression protection: <mechanism>
```
