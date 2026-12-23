# CampusProof IQ — Email Delivery Security

> **Phase:** 1.4  
> **Active Adapter:** `SandboxEmailDeliveryProvider` (development/test only — **NOT real email delivery**)  
> **Crypto Module:** `backend/app/services/delivery_crypto.py`  
> **Database Table:** `delivery_secrets` (`ENABLE` + `FORCE ROW LEVEL SECURITY`)

---

## 1. Threat Model & Core Guarantee

Raw activation tokens must **never** appear in plaintext inside:
- `activation_tokens` (stores SHA-256 hash only)
- `outbox_events.payload_json` (stores non-secret UUID pointer `delivery_envelope_id` only)
- `audit_events.metadata_json`
- Application or worker logs
- HTTP API responses

---

## 2. Authenticated Encryption (`delivery_secrets`)

When asynchronous email dispatch is requested:
1. A CSPRNG raw activation token is created and hashed into `activation_tokens`.
2. The raw token is encrypted with **AES-256-GCM** using a random 96-bit nonce.
3. Additional Authenticated Data (AAD) binds the ciphertext to its exact context:  
   `"{purpose}|{user_id}|{key_version}"`  
   Preventing ciphertext swapping across users, purposes, or key versions.
4. Only `nonce_b64`, `ciphertext_b64`, `key_version`, and expiry metadata are stored in `delivery_secrets` (protected by `FORCE ROW LEVEL SECURITY`).
5. The outbox event payload carries only non-secret pointer keys (`delivery_envelope_id`, `activation_record_id`, `user_id`, `tenant_id`, `expires_at`) — ensuring `app.services.outbox_service.enqueue_outbox_event()`'s strict `redact_value()` sanitizer never strips the pointer while continuing to block any accidental `secret`/`token` keys.

---

## 3. Runtime Key Configuration & Safe Failure

- **Environment Variable:** `DELIVERY_ENCRYPTION_KEY` (base64-encoded 32-byte AES-256 key, supplied at runtime via `SecretStr`).
- **Key Version:** `DELIVERY_ENCRYPTION_KEY_VERSION` (default `"v1"`).
- **Never Committed:** No default or fallback key exists in source control.
- **Validation:** Invalid base64 or wrong byte length fails configuration validation cleanly at startup.
- **Unconfigured Behavior:** If `DELIVERY_ENCRYPTION_KEY` is unset:
  - Institutional user provisioning still succeeds safely (`pending_activation`), returns `delivery_status = "unconfigured"`, and writes **no** plaintext token or outbox email event.
  - Direct calls to `encrypt_delivery_secret` / `decrypt_delivery_secret` raise `ServiceUnavailableError` (`503`) without exposing key metadata.

---

## 4. Retry Safety & Expiry

- On retry, the relay loads `delivery_secrets` `FOR UPDATE`, verifies `consumed_at IS NULL` and `expires_at > now`, and checks that the linked `ActivationToken` has not been used or invalidated.
- A delivery retry **never** invalidates a still-valid activation token.
- Once dispatched, `consumed_at` is stamped inside the relay transaction for idempotency.
- Expired or consumed rows are retained only per retention policy and should be periodically purged by a maintenance job.

---

## 5. Sandbox Provider Disclaimer

`SandboxEmailDeliveryProvider` is the **only** delivery adapter configured in Phase 1.4. It does **not** transmit real SMTP or cloud emails. No paid email provider has been selected or integrated pending product-owner approval (`OQ-023`).
