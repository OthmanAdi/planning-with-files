---
description: Show the active planning-with-files plan (id, mode, attestation, current phase, phase counts)
---
Call `pwf_status` without modifying files. Report the effective plan directory, selector and source when available. Surface any selection warning, conflicting shell pin or nested project. If the plan is unavailable, report the reason and stop.

Summarize mode, attestation presence and validity, current phase, phases complete / total and the in_progress count. Flag required missing or invalid attestations. Phase counts alone cannot verify the deliverable.
