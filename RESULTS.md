# Pipeline Benchmark Results

Measured end-to-end runs on `data/churn-bigml-80.csv` (2,666 rows × 20 cols, target: `Churn`, model: `deepseek/deepseek-v4.1-flash-1017`).

## Run Progression (`v1` → `v4`)

| Run | Configuration | Passed | Retries | Wall Time | LLM Calls | Input Tokens (KV Cached) | Output Tokens |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`v1`** *(Baseline)* | `batch=1`, 4 workers, default reasoning | 27/27 | 1+ | 215.76s | 30 | 86,009 (77.4%) | 186,903 |
| **`v2`** | `batch=4`, 4 workers, default reasoning | 28/28 | 6 | 231.12s | 15 | 43,000 (81.6%) | 176,817 |
| **`v3`** | `batch=3`, 6 workers, `high` Planner + `low` Workers | 25/25 | 5 | 130.34s | 16 | 41,374 (84.8%) | 92,950 |
| **`v4`** *(Latest)* | `batch=3`, 8 workers, `Batch 1` KV warm-up + `0.3s` stagger + strict `qid`s | **26/26** | **0** | **96.14s** | **11** | **29,807** (79.0%) | **75,475** |

## Key Gains (`v1` → `v4`)
- **2.2× faster end-to-end:** `215.76s` → **`96.14s`**
- **63% fewer LLM calls:** `30` → **`11`** (minimum possible: 1 Planner + 9 Batches + 1 Synthesizer)
- **65% fewer input tokens:** `86,009` → **`29,807`** (`79.0%` KV cache hit)
- **60% fewer output tokens:** `186,903` → **`75,475`**
- **100% first-pass reliability:** `0` retries across all 26 generated scripts

## `v4` Stage Timing Breakdown
- **Planner (`reasoning_effort="high"`):** `36.3s` (26 questions)
- **Batch 1 (KV Warm-up):** `14.3s` (3/3 passed)
- **Batches 2–9 (8 parallel workers, `0.3s` stagger):** `29.4s` (23/23 passed)
- **Synthesizer (`reasoning_effort="low"`):** `16.1s`

## Docker Sandbox Baseline (Before Optimization)
- **Image (`sandbox:latest`):** `646 MB` (`pip install` layer: `363 MB`)
