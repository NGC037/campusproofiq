# Configuration architecture

## Ownership and storage

Platform administrators own the registry in `configuration_definitions`. Each definition declares a JSON value type, default, supported scope levels, validation constraints, whether tenant overrides are allowed, whether approval is required, whether a restart is required, sensitivity, and deprecation state. Values are stored separately from their append-only versions. `configuration_values.current_version` is a pointer; each edit creates a version with actor, reason, timestamp and JSON value. Reset creates a tombstone version so history remains intact and lookup falls through to the next scope.

Configuration resolution checks department, college (tenant), university, then platform override, followed by the registered default. Scope authorization is enforced in the API and again through PostgreSQL row level security. Updates require the caller's expected version and lock the current value row, returning a conflict on stale writes. The service validates declared primitive/JSON types and supported schema bounds before persistence. Definitions and history are not silently overwritten.

Sensitive definitions do not expose values or accept secret material through this API. Runtime credentials remain deployment/secret-manager managed. High risk definitions can require an approval request; approval records reviewer and reason, and application checks the original expected version.

## Runtime integration

Institution import preview limits read the registered platform settings for upload bytes, rows, uncompressed workbook bytes and preview lifetime. Existing deployment settings remain safe fallbacks. Settings without a registered runtime consumer do not change application behavior merely because an administrator writes a value.

There is no application cache in this phase; reads use PostgreSQL and therefore see committed versions directly. This avoids cache invalidation drift, with database reads as the current performance tradeoff. Restart-required metadata is surfaced for operators; it does not restart a process.

## Operational setting classification

| Setting family | Classification | Control |
| --- | --- | --- |
| Import bytes, row count, uncompressed size, preview lifetime | Platform configurable business limits | Registered bounded integer definitions, consumed by import preview; deployment values are fallbacks |
| Access, refresh, activation and password-reset lifetimes | Environment configuration with security bounds | Pydantic Settings constrains minimum/maximum; no tenant override |
| Cookie security, trusted proxy list and rate limits | Security/deployment configuration | Environment-controlled and validated; not ordinary tenant settings |
| Delivery encryption key and provider credentials | Secret material | Runtime secret environment or future approved secret manager; never JSONB configuration |
| Outbox batch size, poll interval and stale claim | Environment operations settings | Existing validated worker settings; no dynamic DB mutation in this phase |
| Maintenance retry cap | Platform operations setting | Persisted job `max_attempts` with a hard runner ceiling of three |
| Retry backoff, cleanup interval and delivery-secret retention | Fixed operational policy for now | No exposed setting until an owner and retention requirement are defined |
| Import file formats and CSV/XLSX parser rules | Product/security validation invariant | Supported formats remain enforced in parser code |

This phase wires import safety limits to persistent configuration. Other settings above remain in their existing validated environment or code boundary; the registry does not claim to control them.

## Security boundary

The platform registry is visible for read and writable only with platform authorization. Scoped values use transaction-local tenant or university context and forced RLS. SQL scope checks constrain tenant, department, and university data. Audit events record setting key, scope, version, actor and reason, never a sensitive value. Definitions cannot be changed by institutional administrators.

## Future extension

New settings should be added as registry definitions with explicit type, safe default, scope policy and validation, then connected to a runtime consumer. Secret fields should be integrated with the deployment secret manager separately. Any future cache should key by definition and scope and invalidate only after a committed version change.
