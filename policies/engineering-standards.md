# Generic Engineering Standards

These standards apply across all harnesses (`A`–`D`) regardless of target application domain or technology stack.

## 1. Specification Traceability
- Every functional requirement, business rule, API contract, and acceptance criterion in the supplied application pack must be traceable to implementation and automated tests.
- Unspecified assumptions must be documented explicitly in the delivery summary without contradicting the application pack.

## 2. Architecture & Maintainability
- Maintain clear separation of concerns between presentation, domain/application logic, persistence, and external service integrations.
- Isolate external dependencies behind injectable abstractions/interfaces so deterministic test doubles can replace live external services without code edits.
- Keep configuration externalized via environment variables or structured config files; never hardcode environment-specific endpoints or secrets.

## 3. Code Quality & Verification
- Code must compile/build cleanly and pass all configured linters, type checks, unit tests, integration tests, and end-to-end tests required by the application pack.
- Prefer small, cohesive modules, explicit error handling, and deterministic tests (no reliance on live external networks or wall-clock flakiness in deterministic test suites).
- Pin dependency versions according to the supplied application pack and verify reproducible builds.

## 4. Observability & Operability
- Provide structured logging with correlation/request context and appropriate log levels without leaking sensitive data.
- Expose health/readiness endpoints as specified by the application pack.
- Handle invalid inputs, transient failures, timeouts, rate limits, and malformed upstream payloads gracefully with predictable error envelopes.

## 5. Change & Defect Discipline
- For change scenarios, preserve existing behaviour and backwards compatibility unless explicitly superseded by the change specification.
- For defect scenarios, write a failing regression test that reproduces the defect before applying the minimal, root-cause fix, and verify no regressions occur.
