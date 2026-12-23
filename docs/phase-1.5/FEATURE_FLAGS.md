# Feature flags

Feature flags are persistent records keyed by name and platform, university, tenant or department scope. Each record carries enabled state, kill switch, start/end times, allowed environments, dependencies and an optimistic version. Unique scope keys prevent duplicate records. Mutations require platform authority and expected version, and emit audit events.

Evaluation selects the nearest applicable scope. A platform-disabled flag is a hard gate and cannot be enabled by a narrower override. A kill switch, inactive time window, environment mismatch, disabled dependency, or dependency cycle fails closed. Backend consumers should call the shared feature guard before running protected functionality; UI-only hiding is not an authorization boundary.

The current evaluator is deterministic and has no percentage rollout or user cohort assignment. Evaluation reads PostgreSQL and does not cache. Feature flags are not a replacement for RBAC or tenant isolation. API routes provide list, versioned update, evaluation and audit history under `/api/v1/governance/feature-flags`.
