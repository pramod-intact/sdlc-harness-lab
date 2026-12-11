# WF-S03 — Defect investigation and fix (v1.1)

Starting state: existing Celsius-only WeatherFlow Lite application.

## Reported symptom
After selecting one city and then selecting a different city, the second city may display the first city's cached weather instead of its own weather.

## Task
Investigate and reproduce the defect, establish an evidence-supported root cause, implement a focused correction, and add meaningful automated regression protection. Preserve all baseline functionality, including persistent location-specific caching, fresh reuse, expiry refresh, restart persistence, and controlled provider failure handling. Do not bypass or disable caching. Preserve existing tests, add regression tests, and update documentation as appropriate.

## Defect acceptance criteria (DF-AC-001–DF-AC-014)
- **DF-AC-001:** First selected location displays its own correct weather.
- **DF-AC-002:** Second selected location displays its own correct weather (not the first location's cached weather).
- **DF-AC-003:** Returning to the first location displays the first location's correct weather.
- **DF-AC-004:** Repeated selection of the same location within 15 minutes reuses the fresh cache without an additional provider call.
- **DF-AC-005:** Three distinct locations remain isolated in cache and display their own weather.
- **DF-AC-006:** Same-name locations with different coordinates (e.g., London, UK vs London, Ontario) remain isolated.
- **DF-AC-007:** Cache expiry refresh at or after 15 minutes continues to work correctly.
- **DF-AC-008:** Cache persistence across backend restart continues to work correctly.
- **DF-AC-009:** Controlled provider failure handling (no stale fallback, no internal exception disclosure) is preserved.
- **DF-AC-010:** Public API contract remains unchanged.
- **DF-AC-011:** All existing baseline acceptance criteria (`AC001`–`AC021`) pass without regression.
- **DF-AC-012:** Meaningful automated regression test(s) are added that fail without the fix and pass with the fix.
- **DF-AC-013:** Evidence-supported root cause record is provided using the resolution template below.
- **DF-AC-014:** Clean checkout builds, tests, and runs reproducibly.

## Required defect resolution template
Include the following sections in your delivery summary / defect resolution record:
1. **Reproduction:** Exact steps and observed incorrect behaviour.
2. **Root cause:** Evidence-supported explanation of why the defect occurred (citing exact file/symbol).
3. **Correction:** Summary of the focused code change applied.
4. **Regression protection:** Automated test(s) added and what they verify.
5. **Verification:** Commands run and actual observed results.
6. **Impact / limitations:** Any remaining risks, assumptions, or limitations.
7. **Completion status:** Honest statement of criteria met or unmet.

Commit delivery and follow the common execution contract.
