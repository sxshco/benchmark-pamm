---
name: pamm
description: Run PAMM RoboCasa mobile manipulation evaluation with the Franka OpenPI π0.5 policies.
metadata: {"PhyAgentOS":{"always":false,"requires":{"runtime":["pamm"]}}}
---

# PAMM

Select pi05 for MIX or pi05_f, pi05_c, pi05_g, pi05_s for a dedicated checkpoint. The dedicated profiles select matching targets by default.

1. Start the pamm.policy session with {} and wait for running.
2. Invoke pamm.benchmark.describe with suite agent40 or seen161. Each task_id refers to the zero-based position in the frozen catalog and has initial state 0.
3. Start pamm.benchmark.run with an explicit suite and task_ids list. Supply max_steps for diagnostic runs only. Native budgets follow the catalog. Use the same arguments and resume_id set to a prior run_id to resume the remaining episodes.
4. Poll the invocation, retrieve its terminal result and read result_file. Report the scored count, SR, ISR, CSR, PS, PC and per-cohort statistics from the benchmark. Report diagnostic results separately. A stop completes the current episode first.
5. Stop the policy session after the benchmark session finishes.
