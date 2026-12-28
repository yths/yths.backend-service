---
name: secure-by-design
description: "Use when a change touches authentication, permissions, external input, secrets, sensitive data, dependencies, infrastructure or CI: apply the checks for that kind of change, vet dependencies, run the repo's security tooling and triage findings."
---

# Secure by Design

Conditional skill, any tier. Input: the diff or the plan. Output: security checks, findings and accepted risks for the change report. This skill owns the security check table, dependency vetting and security exceptions. A security-relevant change is at least T2; authentication, permissions, money and cryptography are T3.

## 1. Is the change security-relevant?

Apply this skill when it touches any of:

- login, sessions, tokens, permissions or roles
- input from users, files, the network or other services
- queries, shell commands, file paths, templates, deserialization or redirects built from input
- secrets, keys, personal or financial data, or logs that may contain them
- dependencies, lockfiles, build scripts or container images
- infrastructure, network exposure, cloud permissions or CI workflows
- cryptography or security-relevant randomness

Otherwise stop here.

## 2. Sketch the exposure

- **Asset:** what is worth protecting.
- **Entry point:** where untrusted input or an unauthenticated caller reaches the changed code.
- **Control:** what enforces the rule, and where. Enforcement only in the client is not a control.

## 3. Checks by kind of change

Prefer the framework's built-in mechanism to hand-written code.

| Change | Check |
|---|---|
| Endpoint, route or handler | Authenticated by default. Authorization per object: can user A reach user B's record by changing an identifier? Rate limit where abuse is plausible |
| Input handling | Validate type, length, range and format at the boundary by allow-list. Reject, do not repair |
| Database access | Parameterized queries or the ORM only, including for sort order and table names |
| Process execution | Avoid. Otherwise arguments as a list, never a shell with interpolated input |
| File paths | Resolve and confirm the path stays inside the intended directory |
| Outbound requests to supplied URLs | Allow-list hosts or block internal and metadata addresses; do not follow redirects blindly |
| Rendering | Context-aware encoding by the template engine; no raw HTML from input |
| Deserialization, uploads, archives | No unsafe deserializers on untrusted data; check type and size; guard against path escape and decompression bombs |
| Secrets | From the environment or the secret manager the repo uses. Never in code, committed config, fixtures, logs, error messages or URLs |
| Sensitive data | Collect and return the minimum; keep out of logs and analytics; encrypt in transit |
| Cryptography | Vetted library defaults; no custom schemes; constant-time comparison; cryptographic random source for tokens |
| Errors | Fail closed; no internal details to the caller |
| Infrastructure and permissions | Least privilege: no wildcards, nothing public unless intended, no listener on all interfaces by default |
| CI and build | Pin third-party actions and images to a commit or digest; no secrets for untrusted forks; minimal token permissions |

## 4. Vet dependencies

Before adding or upgrading:

- **Confirm the package exists and is the intended one,** by exact name in the official registry and the project's documentation. Misspelled and invented names are an attack route; a name from memory is not verification.
- Maintained, widely used, compatibly licensed.
- No known vulnerabilities in the chosen version.
- Version pinned, lockfile committed, transitive additions reviewed.
- Caution with packages that run install scripts.

If a check fails or cannot be done, do not add it; say so and offer an alternative.

## 5. Run the security tooling

Use the security tooling recorded in the context brief, on changed files where possible. If the repository has none, run the ecosystem's built-in dependency audit if one exists, do the manual checks above and report the gap.

## 6. Triage findings

1. **Introduced or pre-existing?** Fix what you introduced; report the rest separately.
2. **Reachable** with attacker-influenced input in this system?
3. **Impact** if exploited.

Reachable with real impact: fix before finishing. Not reachable or false positive: record why in one line, with a scoped and commented suppression at most. Unsure: treat as reachable.

## 7. Test the control

Add a negative test for each control the change adds or relies on: the unauthenticated request is refused, the other user's record is denied, the malicious input is rejected.

## 8. Agent conduct

Beyond the core rules on content and secrets:

- Verify that a secret is present, never its value. Do not open secret files to check them.
- Do not run code from outside the repository that you have not read: install scripts, piped downloads, unfamiliar binaries.
- Do not send repository contents or data to external services the task does not require.

## 9. If you find a secret

Do not repeat its value. Report the file and line, state that it should be rotated, and note that removing it from the tree does not remove it from history. Do not rewrite history unasked.

## 10. Exceptions

If the task cannot be done without accepting a risk, stop and get the decision from the user or the owner named in the repo. Record what is accepted, why, who approved and when to revisit.

## Adds to the change report

```
Security: exposure <asset, entry point, control> - checks <rows> - tooling <command, result> or gap
Findings: introduced <n fixed>, pre-existing <list>, dismissed <list with reason>
Dependencies vetted: <name@version>
Accepted risks: none / <risk> - approved by <who>
```
