# Maintenance jobs

The allow-listed runner supports three bounded cleanup jobs: expired delivery secrets (up to 500 per run), old expired import previews and their rows (up to 100 batches, after an additional seven-day retention period), and expired rate-limit buckets (up to 1,000 per run). Jobs are idempotent, serialized with PostgreSQL transaction advisory locks, and record each attempt, outcome, affected count and safe exception class. Each seeded job permits up to three attempts. There is no scheduler automatically started by the API.

Run on demand with the backend maintenance CLI (`python -m app.workers.maintenance --once`), or use its polling mode in a dedicated worker deployment. The API operation to inspect or manually trigger jobs is platform-only. Multiple workers safely skip a job when another holds its lock. Use structured logs and persisted run records for operations; raw exception messages and credentials are not stored.

Import cleanup deliberately waits beyond preview expiry so users have a recovery window. Deletion batches are bounded; run the worker repeatedly to drain backlogs. Before adding jobs, define a stable allow-listed key, retention, batch bound, idempotence behavior and operational owner.
