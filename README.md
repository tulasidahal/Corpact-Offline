# Corporate-Action-Aware Incremental Indicator Maintenance

## Overview

Corporate-Action-Aware Incremental Indicator Maintenance is a financial analytical maintenance system developed within **Laganisutra**, a deployed financial analytics platform for the Nepal Stock Exchange (NEPSE).

The system addresses the computational challenges associated with maintaining technical indicators and screening outputs when historical financial price series are revised.

Instead of unconditionally rebuilding all analytical outputs, the system evaluates symbol-level, dependency-interval and adaptive maintenance strategies while preserving correctness against full recomputation.

This repository provides an independent, self-contained reproducibility artifact containing original computation code, real-world captured financial inputs, selected production reference outputs, benchmark records and automated verification tools.

No access to the production database, external API or another research repository is required.

This artifact accompanies research prepared for the **IEEE International Conference on Data Engineering (ICDE 2027), Industry and Application Track**.

## 1. Key Features

- Corporate-action-aware historical price maintenance.
- Integration of raw and adjusted historical market prices.
- Historical price revision detection.
- Symbol-level incremental maintenance.
- Dependency-interval-based maintenance.
- Adaptive maintenance strategy selection.
- Full recomputation correctness verification.
- Technical indicator and screener maintenance.
- Persistent indicator caches.
- Terminal RSI state preservation.
- Per-symbol checksum-based change detection.
- Selective historical price retrieval.
- End-to-end maintenance benchmarking.
- Database-independent offline reproduction.
- SHA-256 input and computation-source integrity verification.
- Exact numerical indicator verification.
- Windows and Linux replay support.

## 2. Dataset and Experimental Captures

The experimental inputs originate from publicly accessible financial market information associated with the Nepal Stock Exchange and captured during execution of the Corporate Action shadow application on the Laganisutra production infrastructure.

Both captures were exported on November 29, 2026.

The supplied price histories represent the source-data vintage observed at export rather than independently verified historical point-in-time data vintages.

The restatement workloads are controlled simulations constructed from real raw and adjusted historical close prices. They should not be interpreted as independently confirmed historical corporate-action events.

### Experimental Configuration

| Parameter | Sparse Replay | E2E Replay |
|---|---|---|
| Target cutoff | 2026-11-24 | 2026-11-26 |
| Capture date | 2026-11-29 | 2026-11-29 |
| Market universe | 284 | 284 |
| Recorded source calls | 4 | 106 |
| Repetitions per workload | 5 | 5 |
| Selection seed | 42 | 42 |
| Affected symbol workloads | 0, 1, 2, 5, 10, 20, 50, 100, 257 | 0, 1, 5, 20, 100, 257 |
| Total workloads | 9 | 6 |

The recorded inputs preserve the original values, ordering and relevant data types observed at the computation boundary.

No financial input records or experimental measurements have been fabricated.

## 3. System Architecture

The original production implementation retrieves financial data through read-only source adapters.

The offline artifact replaces live source access with recorded input playback while preserving the original computation logic.

The maintenance pipeline consists of:

1. Historical raw and adjusted price retrieval.
2. Symbol-date key validation.
3. Historical price revision detection.
4. Dependency identification.
5. Maintenance strategy selection.
6. Technical indicator recomputation.
7. Screener output maintenance.
8. Terminal indicator state preservation.
9. Cache persistence.
10. Correctness verification against full recomputation.

### Maintenance Strategies

| Strategy | Description |
|---|---|
| FULL | Rebuild all analytical outputs across the supplied universe. |
| SYMBOL | Recompute analytical outputs for affected symbols. |
| INTERVAL | Recompute affected dependency intervals where applicable. |
| ADAPTIVE | Select an appropriate maintenance strategy using the original engine's planning logic. |
| SELECTIVE | Detect changed histories using fingerprints, retrieve affected symbol histories, repair analytical outputs and persist updated state. |

The sparse benchmark evaluates FULL, SYMBOL, INTERVAL and ADAPTIVE maintenance.

The E2E benchmark compares the FULL and SELECTIVE execution paths.

## 4. Supported Indicators and Screeners

The original version 3.0 computation engine maintains six analytical outputs.

| Output | Description |
|---|---|
| `SMA20` | 20-period simple moving average |
| `SMA50` | 50-period simple moving average |
| `SMA200` | 200-period simple moving average |
| `RSI14` | 14-period relative strength index |
| `above_SMA20` | Price-above-SMA20 screening output |
| `SMA50_RSI50_70` | Combined SMA50 and RSI screening output |

Terminal RSI state values are also maintained and independently compared against full recomputation.

## 5. Experiment A — Sparse Incremental Maintenance

### Methodology

Raw and adjusted historical price histories are intersected using matching symbol-date keys.

The original computation engine then evaluates full rebuild, symbol-level, interval-level and adaptive maintenance strategies across nine affected-symbol workloads.

Each method is evaluated using five repetitions.

### Captured Source Data

| Metric | Captured Value |
|---|---:|
| Market universe | 284 |
| Raw source rows | 435,371 |
| Adjusted source rows | 432,603 |
| Matched valid keys | 431,733 |
| Raw-only valid keys | 2,796 |
| Adjusted-only valid keys | 30 |
| Full adjusted snapshot valid keys | 431,763 |

### Historical Revision Workload

| Metric | Captured Value |
|---|---:|
| Old symbols | 284 |
| New symbols | 284 |
| Old matched price rows | 431,733 |
| New matched price rows | 431,733 |
| Dirty symbols | 257 |
| Revised historical closes | 284,241 |
| Structural symbols | 0 |
| Append-only symbols | 0 |
| Added keys | 0 |
| Removed keys | 0 |
| Sparse workload cases | 9 |
| Sparse timing-table rows | 180 |

### Indicator and Screener Changes

| Analytical Output | Changed Common Outputs |
|---|---:|
| SMA20 | 290,152 |
| SMA50 | 296,027 |
| SMA200 | 315,635 |
| RSI14 | 381,701 |
| above_SMA20 | 6,491 |
| SMA50_RSI50_70 | 12,246 |

These values represent the analytical changes observed when replaying the raw-to-adjusted historical price revision workload.

### Incremental Maintenance Correctness

| Verification Metric | Result |
|---|---:|
| Output cells compared per method | 2,590,398 |
| Symbol maintenance errors | 0 |
| Interval maintenance errors | 0 |
| Adaptive maintenance errors | 0 |
| Symbol RSI state errors | 0 |
| Interval RSI state errors | 0 |
| Adaptive RSI state errors | 0 |

All three incremental maintenance strategies reproduced the corresponding full recomputation results for the captured workload.

### Dependency-Interval Metrics

| Metric | Verified Value |
|---|---:|
| Finite-window cells on the same grid | 901,900 |
| Dependency intervals on the same grid | 1,163 |
| Full finite valid cells | 1,221,306 |
| Symbol finite valid cells | 1,212,972 |
| Interval finite valid cells | 901,900 |

### Full Indicator Cache Verification

The complete adjusted snapshot contains 431,763 valid price keys.

Its indicator cache contains six analytical outputs per price key and two terminal RSI state values per symbol.

| Metric | Verified Result |
|---|---:|
| Indicator and terminal state values compared | 2,591,146 |
| Exactly matching values, with NaNs treated as equal | 2,591,146 |
| Differing values | 0 |
| Maximum absolute difference | 0.0 |
| Nonfinite value mismatches | 0 |
| Numerical tolerance introduced | None |
| Verification status | PASS |

The full adjusted snapshot cache and matched-key benchmark contain different numbers of price keys by design.

## 6. Experiment B — End-to-End Maintenance Benchmark

### Methodology

The E2E protocol compares FULL and SELECTIVE maintenance paths.

The FULL path retrieves the complete target price history and rebuilds the analytical outputs.

The SELECTIVE path uses recorded per-symbol CRC32 fingerprint results to identify changes, retrieves affected symbol histories, repairs the corresponding analytical outputs and persists the updated local state.

Each paired repetition performs exact correctness checks covering:

- Historical price keys.
- Dates and closing prices.
- Technical indicator values.
- Screener outputs.
- NaN positions.
- Terminal RSI states.

The original E2E command also validates recorded source checksum results against Python-computed fingerprints, including repeated checksum probes.

### Experimental Configuration

| Metric | Captured Value |
|---|---:|
| Market universe | 284 |
| Valid target price keys | 432,323 |
| Eligible differing symbols | 257 |
| Workload configurations | 6 |
| Repetitions per workload | 5 |
| Total paired repetitions | 30 |
| Recorded source calls | 106 |
| Checksum probes | 10 |
| Output cells checked per pair | 2,593,938 |
| Terminal RSI state cells checked per pair | 568 |
| Reported verification errors per pair | 0 |

### Source-Read Workloads

| Affected Symbols | Full History Rows Read | Selective History Rows Read | Selective Checksum Input Rows | Checksum Result Rows |
|---:|---:|---:|---:|---:|
| 0 | 432,603 | 0 | 432,603 | 284 |
| 1 | 432,603 | 2,461 | 432,603 | 284 |
| 5 | 432,603 | 10,335 | 432,603 | 284 |
| 20 | 432,603 | 38,289 | 432,603 | 284 |
| 100 | 432,603 | 160,910 | 432,603 | 284 |
| 257 | 432,603 | 427,878 | 432,603 | 284 |

The selective checksum scan is not free. Reductions in historical price retrieval do not imply equivalent reductions in total database work.

The recorded checksum results and physical source-row counts are preserved independently from local offline replay timing.

### E2E Correctness Results

| Affected Symbols | Paired Repetitions | Exact Within-Pair Verification |
|---:|---:|---|
| 0 | 5 | PASS |
| 1 | 5 | PASS |
| 5 | 5 | PASS |
| 20 | 5 | PASS |
| 100 | 5 | PASS |
| 257 | 5 | PASS |
| **Total** | **30** | **PASS** |

All six workload configurations successfully completed their five paired repetitions without reported correctness errors.

The E2E capture does not retain full per-repetition indicator arrays for an independent cross-environment array comparison. Exact within-pair checks are enforced by the original command, while the offline verifier independently checks selected deterministic reference artifacts.

## 7. Repository Structure

    corpact_shadow/

    inputs/
        sparse/
            calls/
            manifest.json
        e2e/
            calls/
            manifest.json

    reference_outputs/
        sparse/
        e2e/

    verification/
        sparse/
        e2e/
        local_verification.txt

    replay.py
    verify_reproduction.py
    compare_outputs.py
    requirements.txt
    .python-version
    .gitattributes
    .gitignore
    README.md

### Main Components

| Component | Description |
|---|---|
| `corpact_shadow/` | Original corporate-action computation package |
| `inputs/sparse/` | Recorded sparse maintenance inputs |
| `inputs/e2e/` | Recorded E2E maintenance inputs |
| `reference_outputs/sparse/` | Original sparse benchmark tables, snapshot and indicator cache |
| `reference_outputs/e2e/` | Original E2E sample, checksum and summary tables |
| `verification/` | Original receipts, reference inventories and validation records |
| `replay.py` | Database-independent offline replay launcher |
| `verify_reproduction.py` | Recommended capture-bound verification utility |
| `compare_outputs.py` | Original legacy strict comparison utility |
| `requirements.txt` | Required Python dependencies |

The original server-recorded source-file line endings are preserved where required to maintain computation-source hashes.

## 8. Installation

### Requirements

- Python 3.12 (production capture used Python 3.12.3)
- Django 4.2
- NumPy 2.2.3
- SciPy 1.16.3
- pip
- Windows or Linux
- Sufficient temporary disk space for generated snapshots and indicator caches

No MySQL, ClickHouse, Docker, GPU or external database service is required for offline reproduction.

After installing dependencies, the replay can be executed without a network connection.

### Windows PowerShell

    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt

### Linux

    python3.12 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt

The specified dependencies are intended for an isolated research reproduction environment rather than a publicly accessible Django web service.

## 9. Reproducing the Sparse Experiment

### Step 1: Verify Input Integrity

    python replay.py --inputs inputs/sparse --verify-only

### Step 2: Execute Offline Replay

    python replay.py --inputs inputs/sparse --output replayed_sparse

Expected principal result fields:

    {
      "status": "replay_verified",
      "mode": "raw_adjusted_replay",
      "benchmark": {
        "engine": "3.0",
        "old_symbols": 284,
        "new_symbols": 284,
        "old_rows": 431733,
        "new_rows": 431733,
        "dirty_symbols": 257,
        "revised_closes": 284241,
        "compared_cells_per_method": 2590398,
        "errors_symbol": 0,
        "errors_interval": 0,
        "errors_adaptive": 0,
        "rsi_state_errors": {
          "symbol": 0,
          "interval": 0,
          "adaptive": 0
        }
      },
      "sparse_cases": 9
    }

Execution times, generated run identifiers and machine-specific paths may differ between environments.

### Step 3: Verify Reproduced Results

    python verify_reproduction.py --replayed replayed_sparse

Observed verification output on the validated Windows environment:

    MATCH changes.csv
    MATCH sparse.csv selected fields
    MATCH summary.json (benchmark, sparse cases, source counts)
    MATCH snapshot panels
    MATCH cache array keys
    MATCH cache structural metadata

    CACHE COMPARISON {
      "cells": 2591146,
      "differing_cells": 0,
      "maximum_absolute_difference": 0.0,
      "nonfinite_mismatches": 0
    }

    MATCH indicator cache arrays (NaNs equal, version strings excluded)

    PASS: selected captured server results reproduced; production timing and historical paper parity are not tested.

Successful verification confirms exact agreement of the compared numerical indicator and terminal state arrays and the selected deterministic benchmark results.

## 10. Reproducing the E2E Experiment

### Step 1: Verify Input Integrity

    python replay.py --inputs inputs/e2e --verify-only

Expected output:

    Verified input and computation code hashes: corpact_e2e 106 source calls

### Step 2: Execute Offline Replay

    python replay.py --inputs inputs/e2e --output replayed_e2e

The experiment executes six workload configurations, each containing five paired FULL and SELECTIVE repetitions.

Expected workload progression:

    restate_seed42_k0
    restate_seed42_k1
    restate_seed42_k5
    restate_seed42_k20
    restate_seed42_k100
    restate_seed42_k257

Each workload reports exact within-pair verification results and locally measured timing ratios.

Expected final status:

    {
      "status": "exact_e2e_verified"
    }

The E2E experiment repeatedly processes historical price panels, computes fingerprints, builds indicators and writes compressed local artifacts. It requires substantially more computation and temporary disk space than a single indicator rebuild.

### Step 3: Verify Reproduced Results

    python verify_reproduction.py --replayed replayed_e2e

Observed verification output on the validated Windows environment:

    MATCH metadata.json (workload design, dirty symbols and source counts)
    MATCH samples.csv selected fields
    MATCH samples.json selected fields
    MATCH checksum_probes.csv selected fields
    MATCH checksum_probes.json selected fields
    MATCH summary.csv selected fields
    MATCH summary.json selected fields
    MATCH paper_summary.csv selected fields
    MATCH seed_summary.csv selected fields
    MATCH ASSUMPTIONS.txt

    NOTE: recorded SQL checksum results are replayed and validated against Python fingerprints; live SQL performance is not re-executed.

    PASS: selected captured server results reproduced; production timing and historical paper parity are not tested.

### Experiment Selection

The verifier identifies the corresponding experiment using the input-manifest hash recorded in the completed replay receipt.

The experiment may also be explicitly selected:

    python verify_reproduction.py --replayed replayed_sparse --experiment sparse

    python verify_reproduction.py --replayed replayed_e2e --experiment e2e

Use a fresh output directory for every execution.

A replay must successfully finish and consume the required recorded source calls before its output can be verified.

## 11. Cross-Platform Reproducibility

Both Corporate Action experiments were successfully validated in a native Windows environment on November 30, 2026.

Earlier Linux-based replay validation was also completed during artifact preparation using a minimal Django command-harness substitute.

### Native Windows Validation Results

| Validation Component | Result |
|---|---|
| Sparse experiment execution | PASS |
| Sparse benchmark counters | Exact match |
| Sparse workload configuration | Exact match |
| Historical change records | Exact match |
| Snapshot panels | Exact match |
| Indicator cache array keys | Exact match |
| Structural cache metadata | Exact match |
| Numerical indicator and state values | 2,591,146/2,591,146 matched |
| Nonfinite value mismatches | 0 |
| E2E input and computation-source integrity | PASS |
| E2E recorded source calls | 106 |
| E2E workload execution | 6/6 passed |
| E2E paired repetitions | 30/30 passed |
| Recorded checksum validation | PASS |
| E2E selected reference artifacts | All matched |
| Overall verification | PASS |

### Numerical Reproducibility

No numerical tolerance was introduced into the Corporate Action verifier.

For the sparse experiment, numerical indicator and terminal state arrays must agree exactly, with corresponding NaN positions treated as equal.

The independently checked cache arrays produced:

| Metric | Observed Value |
|---|---:|
| Compared numerical values | 2,591,146 |
| Differing values | 0 |
| Maximum absolute difference | 0.0 |
| Nonfinite mismatches | 0 |

Compressed-container bytes and embedded NumPy or SciPy version strings are not required to match when the numerical arrays and required structural metadata agree.

The original and reproduced cache SHA-256 sidecars are independently checked against their respective files.

Exact numerical equivalence is distinguished from byte-for-byte identity of compressed files.

For the E2E experiment, exact within-pair indicator correctness is enforced by the original computation command. Selected deterministic workload and result fields are then independently compared against the captured server reference outputs.

No original computation algorithms, captured inputs or production reference values were modified to obtain agreement.

## 12. Benchmark Timing and Interpretation

The repository retains the original captured timing tables for provenance and experimental analysis.

### Sparse Timing Scope

The sparse benchmark measures in-memory maintenance, including fresh planning and computation.

The full rebuild baseline does not require an incremental planner.

The measured maintenance scope excludes:

- Source extraction.
- Input preparation.
- Cache loading and initial construction.
- Independent correctness verification.
- Output serialization.

Terminal state generation is included in every maintenance method.

### E2E Timing Scope

The E2E protocol evaluates FULL and SELECTIVE execution paths, including their applicable source-read, fingerprint, maintenance and local persistence stages.

However, offline reproduction plays back previously recorded source responses instead of executing live database queries.

Consequently, local replay timing does not reproduce the original production database execution environment.

Performance results may vary with:

- Processor architecture.
- Operating system.
- Python and numerical library versions.
- Memory availability.
- Storage performance.
- Workload density.
- Number of affected symbols.
- Local compression and cache persistence overhead.

Correctness agreement does not imply identical execution latency or universal incremental speedup.

Original server timing tables are retained as recorded observations, including applicable capture overhead. They are not substitutes for earlier production benchmark measurements.

## 13. Reproducibility and Data Integrity

The artifact preserves:

- Original captured financial input values.
- Recorded source-call ordering.
- Relevant input data types and numerical precision.
- Original version 3.0 computation algorithms.
- Workload selection configuration.
- Deterministic selection seeds.
- Original historical price revision inputs.
- Indicator and screener computation semantics.
- Terminal RSI state maintenance.
- Recorded checksum results.
- Selected original production reference outputs.
- Input and computation-source SHA-256 hashes.
- Original experiment completion and result-hash receipts.

All original input manifests and capture receipts remain unmodified.

Original server output hashes were checked against the supplied capture archives before packaging.

Selected JSON extracts are distinguished from byte-identical original files in the reference inventories.

Original SQL text, unnecessary internal environment metadata and full server logs are not redistributed.

No database credentials are required for offline reproduction.

No production benchmark measurements have been fabricated, modified or substituted.

## 14. Data Availability

The experimental inputs are derived from publicly accessible financial market information associated with the Nepal Stock Exchange.

The repository contains the real captured historical price inputs and selected reference outputs required to reproduce both supplied Corporate Action experiments independently.

The underlying financial data is real, while the restatement workloads are controlled experimental constructions derived from these historical price series.

Original capture classifications are retained as historical provenance rather than new confidentiality designations.

The artifact does not require access to Laganisutra's private production infrastructure.

Public accessibility of the underlying market information is distinct from applicable licensing and redistribution terms.

## 15. Scope and Limitations

The artifact verifies two captured November 2026 experiments:

- Sparse incremental maintenance for the November 24, 2026 cutoff.
- E2E FULL versus SELECTIVE maintenance for the November 26, 2026 cutoff.

The verified scope includes:

- Historical price revision processing.
- Incremental indicator and screener maintenance.
- Dependency-interval computation.
- Terminal RSI state consistency.
- Controlled restatement workload execution.
- Exact sparse indicator cache agreement.
- Within-pair E2E correctness.
- Selected deterministic workload and result comparisons.
- Recorded checksum consistency.

The following limitations apply:

- Captured price histories are not independently verified historical point-in-time data vintages.
- Restatement workloads are controlled simulations rather than confirmed historical corporate-action events.
- The supplied captures do not include the separate append workload.
- The supplied captures do not establish observed snapshot-to-snapshot corporate-action change behavior.
- Full per-repetition E2E indicator arrays are not retained for independent cross-environment array comparison.
- Recorded SQL checksum responses are replayed rather than retrieved from a live database.
- Original production database latency is not independently reproduced.
- Database and network throughput are outside the scope of offline verification.
- Continuous production availability and uptime are not evaluated.
- Historical manuscript experiments not represented by the supplied captures require separate reproduction evidence.
- Selective maintenance does not necessarily outperform full rebuilding for every workload or execution environment.

Local replay timing must not be interpreted as original production benchmark performance.

## 16. Research Context

Corporate-Action-Aware Incremental Indicator Maintenance was developed as part of ongoing research into incremental analytical computation, historical financial data revision, dependency-aware maintenance and scalable financial data engineering.

The artifact accompanies research prepared for the **IEEE International Conference on Data Engineering (ICDE 2027), Industry and Application Track**.

It supports transparent, reproducible and independent evaluation of the captured corporate-action-aware analytical maintenance methodology.

## 17. Citation

If you use this repository or its methodology in academic research, please cite the associated research paper when its final bibliographic information becomes available.

## 18. License

Code and dataset licensing terms are to be specified by the repository maintainers, subject to applicable ownership and redistribution conditions.

## 19. Acknowledgments

This work utilizes financial market information associated with the Nepal Stock Exchange and the financial data processing infrastructure developed within Laganisutra.

The artifact supports reproducible research in incremental financial computation, analytical data maintenance and reliable financial information systems.
