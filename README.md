# Corporate-Action-Aware Incremental Indicator Maintenance

An independent reproducibility artifact for the read-only Laganisutra corporate-action shadow application, developed for the Nepal Stock Exchange (NEPSE). It contains the original computation source, real captured financial inputs, deterministic reference results and a database-free replay launcher. It accompanies research prepared for the ICDE 2027 Industry and Application Track.

## Captured experiments

Both captures were exported on November 29, 2026. The price histories are the source-data vintage observed at export, not verified historical point-in-time vintages. The inputs are real publicly accessible market information, while the restatement workloads are controlled simulations constructed from the real raw/adjusted close histories; they are not observations of actual historical corporate-action events.

| Capture | Sparse replay | E2E replay |
|---|---:|---:|
| Target cutoff | 2026-11-24 | 2026-11-26 |
| Recorded source calls | 4 | 106 |
| Universe | 284 | 284 |
| Repetitions | 5 | 5 |
| Affected symbol workloads | 0, 1, 2, 5, 10, 20, 50, 100, 257 | 0, 1, 5, 20, 100, 257 |
| Selection seed | 42 | 42 |

### Sparse replay

Raw and adjusted price histories are intersected on matching keys, then the original v3 engine tests full rebuild, symbol, interval and adaptive maintenance. Six outputs are computed: SMA20, SMA50, SMA200, RSI14, above_SMA20 and SMA50_RSI50_70; terminal RSI states are also compared.

| Metric | Captured value |
|---|---:|
| Raw source rows | 435,371 |
| Adjusted source rows | 432,603 |
| Matched valid keys | 431,733 |
| Raw-only valid keys | 2,796 |
| Adjusted-only valid keys | 30 |
| Dirty symbols in full matched-key replay | 257 |
| Revised closes | 284,241 |
| Output cells compared per method | 2,590,398 |
| Symbol / interval / adaptive errors | 0 / 0 / 0 |
| Terminal RSI state errors | 0 for all three methods |
| Sparse cases | 9 |
| Sparse timing-table rows | 180 |

The full adjusted snapshot has 431,763 valid keys, and its output cache contains 2,591,146 numerical values (six outputs per key and two terminal state values per symbol). This differs from the matched-key replay workload by design.

### E2E replay

The E2E protocol compares FULL and SELECTIVE paths. The SELECTIVE path uses captured per-symbol CRC32 fingerprint results, fetches changed histories, repairs affected symbols and persists local state. Each pair checks exact dates/closes, indicator values (NaNs equal) and terminal RSI state against a full rebuild. Source checksum parity against Python fingerprints is enforced by the original command, including five repeated probes of each table.

| Metric | Captured value |
|---|---:|
| Valid target price keys | 432,323 |
| Eligible differing symbols | 257 |
| Paired workload repetitions | 30 |
| Checksum probes | 10 |
| Output cells checked per pair | 2,593,938 |
| Terminal RSI state cells checked per pair | 568 |
| Reported verification errors per pair | 0 |

| Affected symbols | Full rows read | Selective history rows read | Selective checksum input rows | Checksum result rows |
|---:|---:|---:|---:|---:|
| 0 | 432,603 | 0 | 432,603 | 284 |
| 1 | 432,603 | 2,461 | 432,603 | 284 |
| 5 | 432,603 | 10,335 | 432,603 | 284 |
| 20 | 432,603 | 38,289 | 432,603 | 284 |
| 100 | 432,603 | 160,910 | 432,603 | 284 |
| 257 | 432,603 | 427,878 | 432,603 | 284 |

The checksum scan is not free: history fetch savings do not imply equal savings in total database work. This capture does not include an append workload or an observed snapshot-to-snapshot change experiment.

## Installation

Use Python 3.12 (production capture: 3.12.3) and the pinned Django 4.2, NumPy 2.2.3, SciPy 1.16.3 versions. No MySQL, ClickHouse, network connection, or other research repository is needed for replay after dependencies are installed. Use an isolated research environment, not a web service.

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Linux:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
# .venv/scripts/activate
python -m pip install -r requirements.txt
```

## Reproduce both captures

Use fresh output directories each time. The E2E workload performs 30 paired repetitions, repeatedly reads recorded price panels, and builds/writes local gzip and NPZ artifacts; it requires substantial computation and temporary disk space.

```sh
python replay.py --inputs inputs/sparse --verify-only
python replay.py --inputs inputs/sparse --output replayed_sparse
python verify_reproduction.py --replayed replayed_sparse

python replay.py --inputs inputs/e2e --verify-only
python replay.py --inputs inputs/e2e --output replayed_e2e
python verify_reproduction.py --replayed replayed_e2e
```

The verifier identifies the corresponding experiment from the input-manifest hash in the completed replay receipt. Alternatively specify `--experiment sparse` or `--experiment e2e`. A replay must consume every recorded source call and finish successfully before verification.

Sparse verification compares all selected benchmark counters, source counts, workload identities, change rows, snapshot panels, cache array keys, structural cache metadata and numerical indicator/state arrays. The cache SHA-256 sidecars are independently checked. Cache values must agree exactly with NaNs equal; NumPy and SciPy version strings, compressed-container bytes and runtime measurements are not required to match. A numerical tolerance has not been introduced.

E2E verification compares the workload configuration, actual selected dirty symbols, source-read counts, checksum-probe counts, method ordering, paired output/state comparison counts, error counts and selected deterministic summary fields. The original E2E command also enforces exact within-pair correctness. The E2E capture does not retain the full per-repetition output arrays for an independent cross-environment array comparison.

## Repository contents

- `corpact_shadow/`: original computation code; live source adapters are disabled for offline use. The original server-recorded line endings are restored where needed to match the source hashes.
- `inputs/sparse/`, `inputs/e2e/`: unchanged typed and compressed captured source-call data and original manifests.
- `reference_outputs/sparse/`: original changes, sparse and timing tables, adjusted snapshot and indicator cache, plus selected deterministic summary fields.
- `reference_outputs/e2e/`: original paired samples, checksum-probe, summary, paper-summary and seed-summary tables and assumptions, plus selected workload metadata.
- `verification/sparse/`, `verification/e2e/`: original completion receipts, output hash receipts, derived reference-file inventory and validation records.
- `replay.py`: file-only replay launcher.
- `verify_reproduction.py`: recommended capture-bound verifier.
- `compare_outputs.py`: original legacy strict comparison utility (not recommended for cross-environment comparison of NPZ metadata).

All original input manifests and receipts remain unmodified. Original outputs were checked against the supplied server result hashes before packaging; selected JSON extracts are clearly distinguished from byte-identical files in the reference inventory. Original SQL text, full server/environment metadata and raw server logs are not redistributed. No credentials are required.

## Validation and scope

Both local replays completed successfully. The sparse verifier matched all 2,591,146 cache values exactly (NaNs equal), and the E2E verifier matched all selected deterministic results across all six workloads and 30 paired repetitions. See `verification/local_verification.txt` for the actual local test results and environment. Native Windows validation with the pinned production dependencies is not yet established by the artifact preparer.

This artifact verifies only the supplied November captures. The recorded checksum results and physical row counts are played back from the original read-only server execution; no live SQL query is rerun. Local replay timing is machine-specific. Original capture timing tables are retained as recorded observations, with capture overhead, and are not substitutes for earlier production benchmarks or independently reproduced database timing. The source-data vintages and full historical manuscript parity remain unverified. No performance measurements have been fabricated or adjusted to obtain agreement.

## Data availability, citation and licensing

The author has identified the underlying NEPSE market data as publicly accessible. The exact capture classification is retained as historical provenance; it is not a new confidentiality designation. The repository includes real inputs and selected reference outputs; public accessibility does not itself establish redistribution rights. The maintainers should confirm applicable data terms, review internal model/table identifiers in the preserved manifests and assign appropriate code and data licenses before publication. No license has been assigned in this package.

Please cite the associated research paper once its final bibliographic information becomes available. The underlying financial data and processing infrastructure originate from NEPSE market information and Laganisutra.
