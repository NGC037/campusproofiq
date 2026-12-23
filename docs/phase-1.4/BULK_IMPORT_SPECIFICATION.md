# CampusProof IQ — Bulk Import Specification (CSV & XLSX)

> **Phase:** 1.4  
> **Import Semantics:** `partial_success` (per-row savepoints on confirm)  
> **Parser Module:** `backend/app/services/import_parser.py`

---

## 1. Two-Phase Workflow

1. **Preview (`POST /api/v1/institution/imports/preview`):**
   - Accepts `.csv` or `.xlsx` multipart upload.
   - Parses, validates headers and every row, checks duplicates within the file and against existing DB rows.
   - Persists `institutional_import_batches` (`status = "previewed"`) and `institutional_import_rows` (`valid` / `invalid` with row-level errors).
   - **Writes zero rows** to `users`, `institutional_memberships`, `role_assignments`, or `student_profiles`.
   - Preview batches expire after `IMPORT_PREVIEW_TTL_HOURS` (default `24` hours).
2. **Confirm (`POST /api/v1/institution/imports/confirm`):**
   - Processes each `valid` row in its own PostgreSQL savepoint (`partial_success` mode).
   - A failure in one row (e.g., race-condition duplicate email) rolls back only that row's savepoint and records the row error without corrupting sibling rows or unrelated tenant data.
   - Repeated calls to `confirm` for an already-confirmed batch are idempotent and return the existing execution report without duplicating accounts.
3. **Inspection:**
   - `GET /api/v1/institution/imports` — lists import batches for the tenant.
   - `GET /api/v1/institution/imports/{batch_id}` — returns batch summary and row-level statuses/errors.

---

## 2. Allowed & Forbidden Columns

- **Required:** `full_name`, `email`
- **Optional:** `phone`, `institutional_identifier`, `department_code`, `graduation_year`, `account_type`, `role_code`
- **Explicitly Rejected (`FORBIDDEN_IMPORT_COLUMNS`):** `password`, `password_hash`, `passwd`, `pwd`, `pass`, `access_token`, `refresh_token`, `activation_token`, `reset_token`, `token`, `secret`, `tenant_id`, `college_id`, `university_id`
- **Unknown Columns:** Rejected (`UNKNOWN_IMPORT_COLUMNS`).
- **Duplicate Headers:** Rejected (`DUPLICATE_IMPORT_HEADERS`).

Tenant ownership is always derived from the authenticated `college_admin`, never from uploaded data.

---

## 3. Hardened Input & Archive Defenses

| Threat | Defense |
|---|---|
| File size abuse | Enforced `IMPORT_MAX_FILE_BYTES` (default `5 MiB`). |
| Row flooding | Enforced `IMPORT_MAX_ROWS` (default `2000` data rows). |
| XLSX ZIP bombs | Magic-byte check (`PK\x03\x04`), max `100` ZIP entries, max compression ratio `100:1`, total uncompressed cap `IMPORT_MAX_UNCOMPRESSED_BYTES` (default `25 MiB`). |
| Macro-enabled workbooks | Rejects any archive containing `vbaproject.bin`. |
| Archive path traversal | Rejects `..` or leading `/` entries inside `.xlsx`; sanitizes uploaded filename to safe display basename. |
| Malformed CSV | Rejects null bytes (`\x00`) and non-UTF-8 byte sequences. |
| CSV formula injection | Flags cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` (allowing leading `+` strictly for numeric phone numbers). |

---

## 4. Row Validation & Persistence Semantics

Each row validates:
- Email format, intra-file duplicates, and existing `users` (case-insensitive).
- Intra-file and existing tenant `institutional_identifier` uniqueness.
- Active `department_code` membership in the caller's tenant.
- Valid `graduation_year`, `account_type`, and permitted tenant role code.
- Zero formula-injection markers.

Imported accounts always start in `pending_activation` with no password (`DEC-008`). Each successful row creates user, membership, optional student profile, role assignment, hashed activation token, encrypted `delivery_secrets` row (when key configured), outbox event, and audit entry.
