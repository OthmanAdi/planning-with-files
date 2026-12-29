import * as fs from "node:fs"
import { fileURLToPath } from "node:url"
import { describe, expect, it } from "vitest"
import { firstInProgressPhase, gateCounts } from "../src/core.js"

const cases = JSON.parse(fs.readFileSync(fileURLToPath(new URL("../../../../tests/fixtures/phase-counts/cases.json", import.meta.url)), "utf8"))

describe("shared phase-count fixtures (#377)", () => {
  for (const fixture of cases) {
    it(fixture.name, () => {
      const { total, complete, in_progress, pending } = fixture
      expect(gateCounts(fixture.plan)).toEqual({ total, complete, in_progress, pending,
        ...(fixture.invalid_structure ? { invalid_structure: true } : {}) })
    })
  }
})

it("keeps the active phase name without the heading separator (#420)", () => {
  const plan = "### Phase 1: Export [complete]\n  ### \t Phase 2: Verify\n- **Status:** in_progress\n"
  expect(firstInProgressPhase(plan)).toBe("Phase 2: Verify")
})

it("handles many unmatched backticks before a hidden status (#432)", () => {
  // Escaping the first tick of each pair leaves a possible single opener,
  // but there is no isolated closing tick anywhere in the rest of the line.
  const line = "- [x] `" + "\\``".repeat(80_000) + " <!-- was [pending] -->"
  const plan = "### Phase 1: Parse\n" + line + "\n**Status:** complete\n"
  expect(gateCounts(plan)).toEqual({ total: 1, complete: 1, in_progress: 0, pending: 0 })
})
