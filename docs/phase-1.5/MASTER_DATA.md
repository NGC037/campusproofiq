# Master data

Master data categories are platform-defined, uniquely keyed registries. Entries have normalized uppercase codes, display name, optional description and JSON metadata, active state, ordering, effective dates, optional parent and a platform or college/tenant scope. Codes are unique per category and scope. Parent entries must be valid in the same category and compatible scope. Entries are archived by deactivation rather than physical deletion, preserving references and auditability.

Platform administrators manage categories and platform entries. College administrators manage entries only in their authorized college. Forced RLS protects entry rows and audit events record create, update and archive actions. Consumers should select active entries effective at the relevant date and should not hard-code user-editable display labels as identifiers.

Routes under `/api/v1/governance/master-data` list categories and entries, create scoped entries, update display/metadata/effective fields, and deactivate entries. Category creation is platform-only.
