# Configuration scope and inheritance

## Supported levels

| Level | Owner | Scope identifier |
| --- | --- | --- |
| Platform | Platform administrator | None |
| University | Authorized university administrator | University UUID |
| College/tenant | College administrator for that college | College UUID |
| Department | College administrator within the department's college | Department UUID |

Definitions declare allowed scopes. Tenant overrides also require `tenant_overrides_allowed`. Department scopes must belong to the authorized college. University RLS context can read/write that university and values can resolve for its colleges. Platform actions use a separate platform role.

## Lookup

The effective lookup order is `department > tenant > university > platform > registered default`. A missing row or reset tombstone falls through. A stored JSON null is distinct from reset only where the definition's type and validation allow it; registered defaults themselves are non-null. The effective response identifies the source scope and version, or `default` with no version.

## Editing and approval

An edit sends `expected_version` (zero when no scoped value exists), a proposed value and a reason. A row lock plus version comparison rejects stale updates. Reset also requires the current expected version and appends a tombstone. Definitions marked approval-required use a change request and platform review; approval applies the proposed version only if its expected version remains current. Review reasons are retained.

## API surface

- `GET /api/v1/governance/configuration/definitions`
- `POST /api/v1/governance/configuration/definitions` (platform)
- `GET /api/v1/governance/configuration/effective/{key}?scope_type=...&scope_id=...`
- `PUT /api/v1/governance/configuration/{key}`
- `GET /api/v1/governance/configuration/{key}/history`
- `GET /api/v1/governance/configuration/{key}/compare`
- `DELETE /api/v1/governance/configuration/{key}/override`
- `POST /api/v1/governance/configuration/change-requests` and review endpoints

RLS is forced for stored values, versions and requests. Platform definitions are globally readable and platform-writable. Do not rely on caller-provided scope identifiers as authorization; the API verifies the principal's grant before binding database context.
