# Generic Security Standards

These baseline security controls apply across all harnesses (`A`–`D`) independent of language, framework, or runtime.

## 1. Input Validation & Output Safety
- Validate and normalize all untrusted inputs (query parameters, path segments, headers, request bodies) at system boundaries against strict type, range, length, and format rules.
- Reject malformed or out-of-range inputs with structured `4xx` responses; never expose raw stack traces or internal file paths to clients.

## 2. Data Access & Injection Prevention
- Use parameterized queries or ORM query builders for all database operations. Never concatenate untrusted input into query strings or shell commands.
- Enforce least-privilege access to local files, databases, and runtime processes.

## 3. Network & Transport Controls
- Restrict Cross-Origin Resource Sharing (CORS) to explicitly configured allowed origins; never use wildcard origins with credentials.
- Enforce explicit timeouts and bounded retries on all outbound HTTP/network calls.
- Prevent Server-Side Request Forgery (SSRF): outbound provider URLs must come only from trusted configuration, never from user-supplied URLs.

## 4. Secrets & Configuration Hygiene
- Never hardcode API keys, tokens, passwords, or private keys in source code, tests, Dockerfiles, or committed configuration files.
- Redact sensitive headers or credentials from structured logs and error reports.

## 5. Dependency & Container Hygiene
- Use pinned, compatible dependency versions specified by the application pack.
- Avoid unnecessary packages, privileged container modes, or running application processes as root when avoidable.
