# WP-07 Compatibility Decisions & Toolchain Alignment Record

Date: 2026-12-10
Baseline: WeatherFlow Lite Application & Snapshot Baseline `v1.2` | Product Specification `v1.1`

## 1. Frontend Test Dependency Major-Version Upgrades (Explicit Compatibility Decision)
During Part A1 security remediation, two frontend **dev-only test dependencies** required major-version updates to eliminate confirmed critical/high/moderate advisories (`GHSA-5xrq-8626-4rwp`, `GHSA-5gmw-xhrv-c9v3`, `GHSA-85c8-ppgw-ccpr`, `GHSA-82fw-gwwq-j7x9`, `GHSA-qxg6-89mg-rqv8`):

| Package | Previous | Updated (`v1.2`) | Scope | Reason | Compatibility Impact |
|---|---|---|---|---|---|
| `vitest` | `3.0.8` | `5.1.2` | `devDependencies` (test runner only) | Eliminates Vitest/tinypool/esbuild advisories | Zero production bundle impact; `vitest run` CLI identical |
| `@testing-library/jest-dom` | `6.6.3` | `8.0.0` | `devDependencies` (DOM matchers) | Peer compatibility with Vitest 5 / React 19 | `frontend/src/testSetup.ts` updated to `import '@testing-library/jest-dom/vitest'` |
| `@testing-library/dom` | *(implicit)* | `10.4.0` | `devDependencies` | Explicit peer dependency required by `@testing-library/react 16.2.0` | Clean `npm ci` with zero peer warnings |

### Technical Specification & Lockfile Consistency Check
- `weatherflow-spec-v1.1/agent/common/technical.md` specifies: `React 19, TypeScript, Vite, Vitest; C# .NET 10 ASP.NET Core REST, EF Core SQLite, xUnit, OpenAPI. Exact compatible toolchain versions to be supplied in frozen environment manifest.`
- Production runtime frameworks remain unchanged: `react 19.0.0`, `react-dom 19.0.0`, `typescript 5.7.3`, `vite 6.4.6` (same Vite 6 major).
- Lockfiles (`canonical-app/frontend/package-lock.json` and `private-enhanced-app/frontend/package-lock.json`) are synchronized with `package.json`, build cleanly (`tsc -b && vite build`), pass all Vitest tests (`4/4` canonical, `5/5` enhanced), and pass `npm audit` with **0 vulnerabilities**.

---

## 2. Official Toolchain Alignment Verification (`.NET 10.0.405` & `Node.js v22.24.0`)

Verified directly against official Microsoft (`https://builds.dotnet.microsoft.com/dotnet/release-metadata/10.0/releases.json`) and Node.js (`https://nodejs.org/dist/index.json` + `SHASUMS256.txt`) release feeds on `2026-12-10`:

| Runtime / Tool | Current Codespace Pin | Verified Target Pin | Release Date | Security Release | Official Checksum Verification (Local Win-x64 Install) |
|---|---|---|---|---|---|
| `.NET SDK` | `10.0.100` | **`10.0.405`** (runtime `10.0.16`) | `2026-12-08` | Yes (`security=True`) | SHA-512 `0f6f74b00a3a610520f722ae54ef00fdd5039df797eae23f42ed705a0d7d156759ca4aedbf888f5039d60d75e9a547e330e03e3f73a567a06c519fb09237c282` **VERIFIED** |
| `Node.js` / `npm` | `v22.14.0` / `10.9.2` | **`v22.24.0`** / **`10.9.9`** (LTS Jod) | `2026-12-07` | Yes (`security=True`) | SHA-256 `4263b6f719b291ceec663d4416100e745429f3981e76eb97d362409e635e3366` **VERIFIED** |
| `Python` | `3.12.16` | **`3.12.16`** | Existing pin | Current | Unchanged |
| `uv` | `0.13.13` | **`0.13.13`** | Existing pin | Current | Unchanged |

### Local Revalidation Under Target Pinned Toolchain (`.NET 10.0.405` + `Node.js v22.24.0`)
- `canonical-app` backend: `dotnet build --configuration Release /warnaserror` (`0` warnings, `0` errors), `12/12` xUnit PASS, `0` NuGet vulnerabilities.
- `canonical-app` frontend: `npm run build` PASS (`955ms`), `4/4` Vitest PASS, `npm audit` `0` vulnerabilities.
- `private-enhanced-app` backend: `dotnet build --configuration Release /warnaserror` (`0` warnings, `0` errors), `12/12` xUnit PASS, `0` NuGet vulnerabilities.
- `private-enhanced-app` frontend: `npm run build` PASS (`1.09s`), `5/5` Vitest PASS, `npm audit` `0` vulnerabilities.
- All 5 independent acceptance + 10-check security suites revalidated cleanly under `.NET 10.0.405` + `Node.js v22.24.0` (`evidence/v1.2-wp07-*`).
- **Parity Requirement:** Before formal experiments, all four experiment Codespaces (`weatherflow-a`–`weatherflow-d`) AND the isolated Docker evaluator container MUST be pinned to `.NET SDK 10.0.405` + `Node.js v22.24.0` (proposed configs in `proposed-configs/`).
