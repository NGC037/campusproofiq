# Integration registry

The registry records integration key, provider/category, configuration status, health status, environment, optional college ownership, required field names, capabilities, last success/failure timestamps and a safe error summary. It stores no credentials. Platform entries are seeded from the approved integration inventory and remain `unconfigured/unknown` until an adapter or operator supplies truthful status. The database is marked configured; its health becomes healthy only after an observed database query. Transactional email is labeled sandbox with real delivery disabled.

The registry is an inventory and health surface, not a generic connector runtime. Object storage, AI, voice, GitHub, code sandboxing, certificate validation, malware scanning, document generation, SIS/ERP, LMS, mailbox parsing and error monitoring entries have no claimed connection unless separately wired and verified. Tenant-specific rows are protected by RLS. Health output omits secret values and uses safe summaries.

Read status through `GET /api/v1/governance/integrations`. Provision credentials via the deployment secret manager and add a provider-specific adapter before marking an external service configured or healthy.
