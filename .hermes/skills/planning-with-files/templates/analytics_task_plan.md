# Task Plan: [Analytics Project Description]

Use this file as the visible roadmap for a data analytics or exploration session. Create it before complex analysis and keep it current as phases change.

## Goal

State what the analysis should determine or produce in one clear sentence.

[One sentence describing the analytical objective]

## Next Step

Record the single analytical action that should happen next. Update it whenever the active phase or immediate action changes.

[The single next analytical action. Update whenever phase status changes.]

## Current Phase

Name the phase currently being worked on.

Phase 1

## Phases

Use only `pending`, `in_progress`, or `complete` for each phase status and update it when work advances.

Check each item after verifying its result. Keep the phase open while any item is unchecked. Record skipped or deferred steps in a note with the reason and any follow-up.

### Phase 1: Data Discovery

Connect to the required data sources, understand their schemas, and assess input quality.

- [ ] Identify and connect to data sources
- [ ] Document schemas and field descriptions in findings.md
- [ ] Assess data quality (nulls, duplicates, outliers, date ranges)
- [ ] Estimate dataset size and query performance
- **Status:** in_progress

### Phase 2: Exploratory Analysis

Inspect distributions, correlations, outliers, and initial patterns before formal testing.

- [ ] Compute summary statistics for key variables
- [ ] Visualize distributions and relationships
- [ ] Identify outliers and anomalies
- [ ] Document initial patterns in findings.md
- **Status:** pending

### Phase 3: Hypothesis Testing

Formalize hypotheses, run appropriate statistical tests, and validate the findings.

- [ ] Formalize hypotheses from exploratory phase
- [ ] Select appropriate statistical tests
- [ ] Run tests and record results in findings.md
- [ ] Validate findings against holdout data or alternative methods
- **Status:** pending

### Phase 4: Synthesis & Reporting

Summarize the evidence, create final visualizations, and document conclusions and limitations.

- [ ] Summarize key findings with supporting evidence
- [ ] Create final visualizations
- [ ] Document conclusions and recommendations
- [ ] Note limitations and areas for further investigation
- **Status:** pending

## Hypotheses

State the questions being investigated as testable hypotheses.

1. [Hypothesis to test]
2. [Hypothesis to test]

## Decisions Made

Record analytical choices, such as test selection or filtering criteria, with their rationale.

| Decision | Rationale |
|----------|-----------|
|          |           |

## Errors Encountered

Record each distinct error, the attempt number, and the resolution. Change the approach before retrying a failed action.

| Error | Attempt | Resolution |
|-------|---------|------------|
|       | 1       |            |

## Notes

- Update phase status as work progresses: `pending` to `in_progress` to `complete`.
- Re-read the goal, next step, and current phase before major analytical decisions.
- Log errors promptly so failed approaches are not repeated.
- Record query results and visual findings in findings.md while the evidence is available.
