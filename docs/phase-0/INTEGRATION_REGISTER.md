# CampusProof IQ — Integration Register & External Dependencies

> **Phase:** 0 — External API, Paid Service & Credential Assessment  
> **Strict Rules:**  
> - **ZERO fake credentials** generated or committed.  
> - **No paid service selected or locked in** without Product Owner approval.  
> - All integrations sit behind **provider-agnostic adapters** (`app/integrations/` & `app/ai/`).  
> - Unconfigured integrations surface honest status (`Active | Sandbox | Disconnected | Degraded | Planned`) in Settings → Integrations Health.

---

## 1. External Integrations Inventory

| # | Integration | Purpose | Proposed Provider (Source) | Paid / Cost Tier | Env Variable Names *(names only)* | Fallback When Unconfigured | Risk / Approval Needed |
|---|---|---|---|---|---|---|---|
| 1 | **Managed PostgreSQL** | System of record, RLS, audit, outbox | **Neon PostgreSQL** (TS) / Local PG 18 (dev) | Free dev tier; **Paid** for prod SLA, PITR & scale | `DATABASE_URL`, `DATABASE_URL_DIRECT` | Local PostgreSQL 18 / Docker PG | Approve prod Neon tier & region (India/Mumbai for DPDP latency/residency!). Verify PgBouncer `SET LOCAL` RLS |
| 2 | **Redis** | Cache, rate limiting, job broker | Local Docker Redis / Managed Redis (Upstash/Redis Cloud) | Free dev; **Paid** for HA prod | `REDIS_URL` | None in prod (required for rate limit/worker) | Confirm worker choice (`OQ-001`) & hosting region |
| 3 | **Object Storage** | Private evidence files, uploaded/dynamic resumes, exports, signed URLs | S3-compatible (**AWS S3 / Cloudflare R2 / MinIO** local) | Free local MinIO; **Paid** S3/R2 usage | `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Local filesystem adapter **dev-only** (never prod) | Approve cloud provider + India data residency requirement (`OQ-009`) |
| 4 | **LLM Provider** | 7 bounded agents, JD extraction, Resume Intelligence, Ed chat, Mock interview rubric | **Groq LLMs** (TS) behind swappable adapter | Free rate-limited tier; **Paid** prod token usage | `LLM_PROVIDER`, `GROQ_API_KEY`, `GROQ_MODEL_PRIMARY`, `GROQ_MODEL_FAST` | Graceful degradation: core deterministic app stays 100% functional; AI banner shown | **Approve Groq DPA, data-retention policy & token budget** (student PII must not train models!) |
| 5 | **Voice / STT / TTS** | AI Mock Interview voice & Floating **Ed** voice | **Deepgram** (TS) behind voice adapter | Free credit; **Paid** per-minute audio | `VOICE_PROVIDER`, `DEEPGRAM_API_KEY` | Text-only interview & chat fallback | **Approve paid budget & voice consent/retention policy** (`OQ-006`) |
| 6 | **GitHub OAuth / App** | Consent-based read-only repo, commit, language, contributor ingestion | **GitHub App / OAuth App** (official REST/GraphQL API) | Free | `GITHUB_APP_ID`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_PRIVATE_KEY` | Manual project/evidence upload continues working | Register org GitHub App; request **minimal read-only** scopes only |
| 7 | **Transactional & Bulk Email** | Account activation links, password resets, notifications, bulk invitations | **AWS SES / Resend / Postmark / SMTP** (adapter) | Free dev (Mailpit); **Paid** prod volume | `EMAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM`, `EMAIL_SANDBOX_MODE` | **Sandbox mode** (logs to Mailpit / DB outbox; explicitly labeled `Sandbox`) | Approve provider, SPF/DKIM/DMARC domain setup & bounce webhook handling (`OQ-009`) |
| 8 | **Coding & SQL Sandbox** | Isolated untrusted code & SQL execution for Machine Tests | **Self-hosted hardened Docker runner** OR Judge0 / managed API | Self-hosted infra cost OR **Paid** managed runner | `SANDBOX_RUNNER_URL`, `SANDBOX_AUTH_TOKEN`, `SANDBOX_TIMEOUT_SEC`, `SANDBOX_MEM_MB` | Manual/mentor coding submission review fallback | **Security-critical decision (`OQ-008`)** — never run untrusted code in API container! |
| 9 | **Certificate QR / Issuer Check** | QR extraction, URL resolution, signature / issuer verification | Open-source (`pyzbar`/OpenCV/Tesseract or `pypdf`) + safe HTTP verifier | Free (OSS) | `CERT_VERIFY_TIMEOUT_SEC`, `CERT_VERIFY_USER_AGENT` | Manual issuer confirmation queue (`pending`) | Enforce SSRF protections on all outbound issuer URL checks |
| 10 | **Malware Scanning** | Scan uploaded PDFs/images/CSV/XLSX before storage promotion | **ClamAV** sidecar container / cloud AV service | Free (ClamAV infra) | `MALWARE_SCAN_ENABLED`, `CLAMAV_HOST`, `CLAMAV_PORT` | Dev warning badge; **block prod launch without scanning** | Include in production Docker/infra spec |
| 11 | **PDF / Excel Generation** | Dynamic resumes, consolidated reports, NAAC/NIRF exports | Open-source (**WeasyPrint / ReportLab** + **openpyxl**) | Free (OSS) | `PDF_ENGINE` | CSV export fallback | Verify Windows/Linux font & WeasyPrint GTK dependencies in Docker |
| 12 | **Email Inbox Parsing (P2)** | Read-only mailbox sync for Email-to-Drive drafts | Gmail API / Microsoft Graph / IMAP | Free API (OAuth verification review) | `MAILBOX_GOOGLE_CLIENT_ID`, `MAILBOX_GOOGLE_CLIENT_SECRET`, `MAILBOX_MS_CLIENT_ID` | Manual requirement/drive creation | Deferred to P2; requires Google OAuth security verification for restricted Gmail scopes (`OQ-010`) |
| 13 | **LeetCode / Competitive Coding (P2)** | Coding problem count / profile stats | **NO official public OAuth API** | N/A | N/A | **Self-submitted profile + screenshot/contest cert + mentor verification** | **HIGH RISK (`OQ-007`):** Do NOT scrape LeetCode or bypass anti-bot/CAPTCHA; violates ToS & guidelines |
| 14 | **College SIS / ERP & LMS (P2)** | Sync authoritative marks, CGPA, attendance, LMS artifacts | Standard CSV/SFTP import first → institution-specific REST connectors | Custom per institution | Tenant-scoped encrypted connector config in DB | CSV/Excel institutional import (`P0`) | Mitigates ERP fragmentation risk (per CSD §9) |
| 15 | **Error Tracking / Monitoring** | Prod exception tracking, uptime & alert routing | Sentry / OpenTelemetry + Grafana/Loki | Free tier / **Paid** prod | `SENTRY_DSN`, `OTEL_EXPORTER_OTLP_ENDPOINT` | Structured JSON stdout logs | Approve vendor & PII scrubbing policy before enabling |

---

## 2. Explicit Policy on Secrets, Mock Providers & External Data Sharing

1. **Zero Real Credentials Stored:** No API keys, OAuth secrets, database URLs, or signing keys are created or committed during Phase 0. Phase 1 will generate `.env.example` containing variable names and safe local placeholders only.
2. **DPDP & Processor Agreements:** Before sending any real student text, resume PDF, source code, or voice audio to **Groq**, **Deepgram**, **Email**, or **Cloud Storage**, institutions require signed **Data Processing Agreements (DPAs)** verifying zero-training retention and approved cross-border transfer compliance (or India-region hosting).
3. **Residency Consideration:** Recommend **Mumbai (`ap-south-1` / India region)** for PostgreSQL, S3, and Redis where supported to minimize latency and simplify Indian institutional procurement / DPDP compliance.
4. **Honest Status Indicators:** Any integration without live credentials must render `Disconnected` or `Sandbox` inside **Settings → Integrations Health**—never silently pretending to be production-active.
