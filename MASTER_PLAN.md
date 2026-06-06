# Pickup Operations Platform - Master Plan

## 1. Purpose

Build a production-shaped MVP for warehouse pickup operations:

- a Flutter mobile application in which drivers create and submit pickup
  requests reliably, including while offline;
- a Next.js operations portal for organization administration, reference data,
  integration settings, request review, retry controls, and a visual event
  timeline;
- a FastAPI backend that owns business rules, audit history, idempotency,
  attachments, background integration jobs, and the Trimble adapter boundary;
- an asynchronous, observable Trimble delivery flow that never makes Trimble
  availability a prerequisite for recording a pickup.

The strongest end-to-end demo must prove:

1. A driver can prepare and submit a complete pickup request without a network.
2. The request remains durable on the device and syncs exactly once when the
   connection returns.
3. The backend stores the request and its immutable event trail before any
   external integration attempt.
4. Operations users can see the request, attachments, status transitions, and
   integration attempts in the web portal.
5. A configured Trimble adapter can deliver the record asynchronously, expose
   the external object ID, and support a safe manual retry.

## 2. Product Boundaries

### 2.1 MVP In Scope

- Multi-organization data isolation.
- Email/password demo authentication with role-based authorization.
- Roles: organization admin, dispatcher/warehouse operator, driver, read-only
  auditor.
- Organization profile and operational settings.
- Driver, warehouse, project/job, item, and unit-of-measure reference data.
- Mobile reference-data download and local caching.
- Pickup request draft, validation, submission, local persistence, sync queue,
  retry, and conflict visibility.
- Item lines with requested/picked quantity and optional condition.
- Notes, timestamps, optional GPS/device metadata, photos, documents, and a
  captured signature.
- Backend idempotency keyed by organization plus `client_request_id`.
- Request lifecycle and append-only domain/audit events.
- Operations portal request list, filters, details, event stack/timeline, and
  integration retry controls.
- Transactional outbox and background integration worker.
- Adapter interface plus deterministic mock adapter.
- Trimble Connect adapter only after credentials, tenant, scopes, API shape,
  and target object strategy are verified; otherwise the mock adapter is the
  accepted MVP integration proof.
- Local Docker Compose environment and deployment-ready configuration.

### 2.2 Explicitly Out of Scope for MVP

- Direct mobile-to-Trimble communication.
- Hard-coding the product around one unverified Trimble API.
- Full ERP, TMT, TruckMate, ProjectSight, or inventory reconciliation.
- Route planning, fleet telemetry, dispatch optimization, payments, or billing.
- Real-time collaborative editing of the same draft.
- Full device management or mobile application distribution automation.
- Arbitrary workflow builders.
- Destructive deletion of operational/audit records.
- AI-agent, chat, content-generation, Qdrant, ElevenLabs, carousel, and video
  features inherited from the source project.

## 3. Current Repository Assessment

The repository is a useful technical shell but not a pickup product.

### 3.1 Reusable Foundations

- `backend/app/main.py`: FastAPI entry point and CORS setup.
- `backend/app/config.py`: environment-backed Pydantic settings.
- `backend/app/memory/database.py`: async SQLAlchemy/PostgreSQL connection
  pattern.
- `backend/app/services/storage.py`: S3-compatible storage concept.
- `frontend/`: Next.js 15, React 19, TypeScript, Tailwind, standalone Docker
  build.
- `mobile/`: Flutter application shell with Provider and HTTP dependencies.
- `docker-compose.yaml`: local backend, web, PostgreSQL, and MinIO topology.
- `k8s/`: deployment examples that can be adapted after the product stabilizes.

### 3.2 Components to Replace or Retire

- LangGraph/LLM agent graph, tools, prompts, chat APIs, conversation models, and
  Qdrant memory.
- Content creator and media generation flows.
- Chat-oriented web and mobile screens.
- Qdrant and AI provider configuration.
- `create_all` as a schema-management strategy; use versioned Alembic
  migrations.
- Public-object assumptions in storage; operational attachments require
  authorized access or short-lived signed URLs.

### 3.3 Existing Quality and Repository Risks

- Only a few backend tool smoke tests exist; web and mobile have no meaningful
  test coverage.
- The backend registers `conversations_router` twice.
- API errors, authentication, authorization, tenancy, migrations, and worker
  execution are absent.
- Flutter platform folders are not present in tracked files, so the mobile
  project must be normalized before device builds.
- Generated Flutter `.dart_tool` content is tracked and must be removed from
  source control in a scoped cleanup.
- The current frontend `lint` command is incompatible with modern Next.js
  defaults and must be replaced with explicit ESLint/type-check commands.
- Kubernetes manifests and README describe the obsolete AI-agent product.

## 4. Architectural Principles

1. **Backend-owned workflow.** The backend is the business source of truth.
   Trimble is an external destination, not the coordinator of the pickup flow.
2. **Local-first mobile writes.** A driver action first commits to the local
   database, then enters a durable sync queue.
3. **At-least-once transport, exactly-once business effect.** Mobile and worker
   delivery may retry; idempotency and unique constraints prevent duplicates.
4. **Transactional state and events.** Request state changes, audit events, and
   outbox messages are committed in the same PostgreSQL transaction.
5. **Immutable operational evidence.** Submitted requests and audit events are
   not silently overwritten or hard-deleted.
6. **Tenant isolation by construction.** Every organization-owned query and
   uniqueness rule is scoped by `organization_id`.
7. **Adapter isolation.** Product code depends on an integration protocol, not
   on Trimble-specific response shapes.
8. **Explicit status vocabularies.** Mobile sync state, pickup business state,
   and external integration state are separate concepts.
9. **Secure attachments.** Files remain private; clients receive authorized
   upload/download capabilities with content-type and size validation.
10. **Incremental replacement.** Remove obsolete AI code only as its
    replacement lands, preserving a runnable repository at every accepted
    phase.

## 5. Target System

```text
Flutter Mobile
  local SQLite database
  attachment file cache
  durable sync queue
  connectivity-triggered/manual retry
          |
          | HTTPS REST, bearer token, idempotency
          v
FastAPI API ---------------------- Next.js Operations Portal
  auth/RBAC                          organization settings
  pickup domain                     reference data
  upload authorization              pickup queue/detail
  sync/status APIs                  visual event stack
  admin APIs                        integration status/retry
          |
          | single PostgreSQL transaction
          v
PostgreSQL
  operational tables
  append-only pickup events
  integration deliveries
  transactional outbox
          |
          | claimed jobs with locking/backoff
          v
Background Worker ---- Adapter Registry ---- Mock / Trimble Connect / future
          |
          v
Private S3-compatible object storage (MinIO locally)
```

## 6. Domain Model

All mutable organization-owned records include `id`, `organization_id`,
`created_at`, `updated_at`, and where appropriate `archived_at`.

### 6.1 Identity and Tenancy

- `organizations`
  - name, slug, timezone, default locale, settings JSON.
- `users`
  - email, password hash, display name, active flag.
- `organization_memberships`
  - organization, user, role, active flag.
- `driver_profiles`
  - membership/user link, employee/external reference, phone, optional license
    metadata.
- Access tokens contain user and active organization context; the server always
  verifies membership and role.

### 6.2 Reference Data

- `warehouses`
  - code, name, address, coordinates, active flag.
- `projects`
  - code, name, customer/reference metadata, active flag.
- `items`
  - SKU/code, name, description, unit, active flag.
- `reference_catalog_versions`
  - organization-level monotonic version or updated watermark for mobile sync.

Reference records are archived rather than deleted if already used by a pickup.
Submitted pickup lines store snapshots of display-critical fields so historical
records remain intelligible after catalog changes.

### 6.3 Pickup Aggregate

- `pickup_requests`
  - server UUID;
  - `organization_id`;
  - globally unique client UUID `client_request_id`;
  - human-readable organization-scoped request number;
  - driver, warehouse, and optional project references plus snapshots;
  - business status;
  - notes;
  - occurred/submitted timestamps;
  - offline-created flag;
  - optional GPS and device metadata;
  - aggregate revision;
  - created/updated timestamps.
- `pickup_request_items`
  - request ID, item reference and snapshot, quantity, unit, condition, notes,
    stable client line ID.
- `pickup_attachments`
  - request ID, attachment kind, storage key, original filename, MIME type,
    byte size, checksum, upload status, stable client attachment ID.
- `pickup_signatures`
  - request ID, signer name, signed timestamp, storage key, checksum.

### 6.4 Events and Integration

- `pickup_events`
  - append-only sequence per request;
  - event type, actor type/ID, timestamp;
  - prior/new status where relevant;
  - structured payload with non-secret operational metadata;
  - correlation ID and source (`mobile`, `web`, `system`, `integration`).
- `integration_connections`
  - organization, provider, adapter type, enabled flag;
  - non-secret settings;
  - encrypted secret reference or encrypted credential payload;
  - health/verification status and last checked timestamp.
- `integration_deliveries`
  - request, connection, status, attempt count, next attempt;
  - external object ID/URL;
  - last error code and redacted message;
  - timestamps and uniqueness key.
- `outbox_messages`
  - aggregate ID/type, event type, payload, availability timestamp, lock,
    attempt count, processed/dead-letter timestamps.

## 7. State Machines

### 7.1 Pickup Business Status

Initial MVP:

```text
draft -> submitted -> acknowledged
                  \-> rejected
```

- `draft` is primarily local and may exist on the server only if later enabled.
- A mobile submission creates the backend request directly as `submitted`.
- `acknowledged` and `rejected` are controlled by authorized operations roles.
- Corrections after submission are represented by explicit events or a future
  amendment flow, never invisible mutation.

### 7.2 Mobile Sync Status

```text
local_draft
  -> queued
  -> syncing
  -> synced
  -> retry_wait -> syncing
  -> blocked_conflict
  -> permanent_failure
```

This state exists on device and must not be conflated with pickup business
status or Trimble delivery state.

### 7.3 Integration Delivery Status

```text
not_configured
pending
processing
succeeded
retry_wait
failed
dead_letter
```

- The pickup remains successfully submitted even if integration delivery fails.
- Automatic retries use bounded exponential backoff with jitter.
- Manual retry is authorized, audited, and idempotent.

## 8. API Contract Direction

Use versioned endpoints under `/api/v1`. Pydantic request/response models are
the canonical contract and generate OpenAPI used by web/mobile development.

### 8.1 Authentication

- `POST /api/v1/auth/login`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`
- `GET /api/v1/me`

MVP can use short-lived access tokens and rotating refresh tokens. Refresh token
storage must be secure on mobile and HTTP-only on web, with no secrets in local
storage or logs.

### 8.2 Mobile Bootstrap and Reference Sync

- `GET /api/v1/mobile/bootstrap`
- `GET /api/v1/reference-data?since=<watermark>`

Responses include organization settings, permissions, active catalogs, server
time, and a next watermark. The API must support a full refresh if the local
watermark is unknown or invalid.

### 8.3 Pickup Submission and Status

- `POST /api/v1/pickup-requests`
- `GET /api/v1/pickup-requests/{id}`
- `GET /api/v1/pickup-requests/by-client-id/{client_request_id}`
- `GET /api/v1/pickup-requests/{id}/events`

Submission requirements:

- `Idempotency-Key` equals or derives from `client_request_id`.
- A uniqueness constraint covers organization plus client request ID.
- Replaying the same semantic payload returns the existing result.
- Reusing the key with a materially different payload returns a typed `409`
  conflict and does not mutate the original.
- The response includes server ID, request number, business status, integration
  status, aggregate revision, and server timestamps.

### 8.4 Attachment Flow

Preferred flow:

1. Client creates/queues a local attachment with checksum.
2. Client requests an upload authorization or uploads through an authenticated
   backend endpoint.
3. Storage validates size, type, and organization/request ownership.
4. Client submits or finalizes attachment metadata.
5. Download uses an authorized backend response or short-lived signed URL.

Exact pre-submit/post-submit sequencing is finalized in its phase plan, but the
system must preserve offline durability and idempotent attachment registration.

### 8.5 Web Operations

- CRUD/archive endpoints for organization, members, drivers, warehouses,
  projects, and items.
- Paginated/filterable pickup list.
- Pickup detail and event timeline.
- Acknowledge/reject commands with optimistic revision check.
- Integration connection configure/verify/disable endpoints.
- Delivery retry endpoint and attempt history.

### 8.6 Error Envelope

All APIs return stable machine-readable errors:

```json
{
  "error": {
    "code": "pickup.idempotency_payload_mismatch",
    "message": "Safe user-facing summary",
    "details": {},
    "correlation_id": "uuid"
  }
}
```

Do not expose credentials, raw provider responses, SQL details, or stack traces.

## 9. Mobile Offline Design

### 9.1 Local Persistence

Adopt a typed SQLite persistence layer, selected in the phase plan after
checking current Flutter compatibility. It stores:

- current session and organization metadata, excluding plaintext secrets;
- warehouses, projects, items, and catalog watermark;
- pickup drafts and item lines;
- local attachment paths and checksums;
- durable sync operations and attempt metadata;
- server reconciliation fields and last typed error.

### 9.2 Write and Sync Semantics

- Generate UUIDs on device for the request, lines, and attachments.
- Save every field change transactionally to local storage.
- Submission validates locally, marks the request immutable for ordinary edits,
  and enqueues a sync operation in the same local transaction.
- A single sync coordinator serializes work per request while allowing future
  bounded concurrency across requests.
- Sync starts on app launch/resume, connectivity restoration, user retry, and
  optional background execution supported by the platform.
- Timeouts and 5xx/network errors retry; authentication errors pause for login;
  validation failures become actionable permanent failures; payload conflicts
  become visible blocked conflicts.
- App termination at any point must leave enough persisted state to resume.

### 9.3 Mobile UX

- Login and organization context.
- Pickup inbox/history with local and server status badges.
- Guided request form: warehouse/project, items/quantities, evidence, review,
  submit.
- Strong offline indicator without blocking work.
- Per-request sync details and manual retry.
- Submitted request detail and event history.
- Accessible controls, clear loading/error/empty states, and no color-only
  status communication.

## 10. Web Portal Design

Primary navigation:

- Operations: pickup queue.
- Pickup detail: summary, lines, evidence, integration panel, event stack.
- Reference data: warehouses, projects, items, drivers.
- Organization: profile, members, roles.
- Integrations: provider connection, verification, mapping, delivery history.

The visual event stack is a first-class product surface:

- newest/oldest ordering control;
- status transition markers;
- actor, source, exact timestamp, and correlation information;
- compact structured details for submission, acknowledgment, retry, success,
  and failure events;
- filters by event family;
- redacted errors and expandable safe technical details;
- deterministic ordering by request sequence, not client clock alone.

## 11. Trimble Integration Strategy

### 11.1 Adapter Protocol

The application layer calls a provider-neutral contract such as:

- `verify_connection(connection)`;
- `create_or_update_pickup(delivery_context)`;
- `upload_attachment(external_parent, attachment)`;
- `get_delivery_status(external_id)` where supported;
- normalized retryability/error classification.

Adapters return normalized results:

- success with external ID and optional URL;
- retryable failure with provider code and safe message;
- permanent failure with provider code and safe message.

### 11.2 MVP Implementations

1. `MockTrimbleAdapter`
   - deterministic success/failure/delay modes;
   - records normalized outbound payloads;
   - supports demos and automated tests without external credentials.
2. `TrimbleConnectAdapter`
   - implemented only against verified official API documentation and client
     credentials;
   - initially targets a confirmed artifact strategy, likely a ToDo/Topic plus
     a generated request summary and attachments;
   - credentials remain server-side and encrypted/redacted.

### 11.3 Unknowns Requiring Client Confirmation

- Exact Trimble product and region/tenant.
- OAuth flow, scopes, service-account availability, and token lifetime.
- Target project/workspace selection.
- Object type and mandatory custom fields.
- Attachment API limits and supported file types.
- Whether external updates must sync back into this platform.
- Sandbox availability, rate limits, and webhook support.

These unknowns do not block core MVP development because the adapter boundary
and mock implementation provide the same internal contract.

## 12. Security, Privacy, and Audit

- Passwords use an established adaptive password hash.
- Tokens and provider secrets are never committed or returned to clients.
- Integration secrets are encrypted at rest or referenced from a secret store.
- Every protected query enforces active organization membership.
- Role checks live in backend dependencies/services, not only in UI.
- Attachment access verifies organization and request ownership.
- Validate MIME type, extension, size, checksum, and image/document allowlist.
- Sanitize filenames and generate server-owned storage keys.
- Rate-limit login, upload authorization, submission, and manual retry paths.
- Use UTC in storage and ISO 8601 at API boundaries; render organization
  timezone in UI.
- Audit auth-sensitive and operational actions without logging request secrets,
  signatures, raw location payloads, or provider tokens.
- Define retention/export/delete policy before production; MVP avoids hard
  deletion of submitted operational evidence.

## 13. Observability and Operations

- Structured JSON logs with correlation ID, organization ID, request ID, job ID,
  and adapter type where safe.
- Health endpoints separate liveness and dependency readiness.
- Metrics:
  - pickup submission count and latency;
  - duplicate/idempotent replay count;
  - mobile sync failures by typed code;
  - pending/retry/dead-letter delivery counts;
  - delivery attempts and latency by adapter;
  - worker lag and oldest pending outbox age;
  - attachment upload failures.
- Worker claims jobs with PostgreSQL locking and survives restarts.
- Dead-letter operations are visible and manually recoverable.
- Database backups and object-storage durability are documented before
  production launch.

## 14. Testing Strategy

### 14.1 Backend

- Unit tests for state transitions, permissions, idempotency fingerprinting,
  retry classification, and adapter normalization.
- Service/API integration tests against PostgreSQL for tenant isolation,
  submission replay/mismatch, transactional events/outbox, pagination, and
  command authorization.
- Storage tests using MinIO or a controlled test double.
- Worker tests for claiming, retry schedule, duplicate execution, crash
  recovery, success, and dead-letter behavior.
- Alembic upgrade tests from an empty database.

### 14.2 Web

- Type checking and ESLint.
- Component tests for status/event rendering and forms.
- API-boundary tests with generated or shared types where practical.
- Browser-level happy path: login, manage reference data, find pickup, inspect
  timeline, retry failed integration.

### 14.3 Mobile

- Dart analysis and formatting.
- Unit tests for local models, validation, repository, and sync classification.
- Widget tests for offline banner, request wizard, status states, and retry UX.
- Integration test covering offline creation, app restart, reconnection,
  idempotent sync, and status reconciliation.

### 14.4 Cross-System

- Docker Compose smoke test.
- End-to-end seeded demo using mock adapter.
- Contract tests that verify OpenAPI-critical payloads used by web/mobile.
- Failure drills: network timeout after server commit, duplicate mobile submit,
  worker restart mid-delivery, provider 429/5xx, invalid attachment, expired
  token, and organization boundary attempts.

## 15. Delivery Phases

Each phase is planned by Cursor, reviewed by Codex, implemented by Cursor,
reviewed with diff and tests by Codex, committed as one accepted phase commit,
and then held for user testing. No later phase starts without explicit user
acceptance.

### Phase 01 - Product Foundation and Backend Domain Core

**Goal:** Replace the AI-agent runtime with a clean, migration-backed pickup
platform foundation and prove an atomic, idempotent pickup submission.

**Scope:**

- Rename product configuration and documentation surfaces used at runtime.
- Remove Qdrant/LLM startup coupling and obsolete backend route registration.
- Establish modular backend layout for identity, organizations, catalog,
  pickups, integrations, and shared infrastructure.
- Introduce Alembic and an initial schema for organizations, users/memberships,
  core reference data, pickup aggregate, pickup events, integration delivery,
  and outbox.
- Seed one demo organization, admin/operator/driver users, warehouse, project,
  and items through an explicit development seed command.
- Implement provisional authenticated development context or minimal login as
  required to exercise tenant-scoped APIs; full session hardening belongs to
  Phase 02.
- Implement `POST /api/v1/pickup-requests`, lookup by server/client ID, detail,
  and events with validation and idempotency semantics.
- In the same database transaction, create the submitted request, initial
  events, pending delivery, and outbox message.
- Replace obsolete backend tests with focused domain/API tests.
- Update Docker Compose to remove Qdrant and provide backend, PostgreSQL, MinIO,
  and a worker-ready service shape without claiming the worker is complete.

**Out of scope:** production auth, mobile UI, web portal, real attachment
uploads, live worker processing, and real Trimble calls.

**Acceptance gate:**

- Fresh migrations and seed complete successfully.
- A valid request creates one pickup, ordered events, one delivery, and one
  outbox record atomically.
- Exact replay returns the existing pickup; mismatched replay returns typed
  conflict; no duplicate rows are created.
- Cross-organization reads are denied by tests.
- Backend lint and focused tests pass in a documented local command.

### Phase 02 - Authentication, Membership, and Organization Administration

**Goal:** Provide secure organization context and role-controlled administration
for web and mobile clients.

**Scope:**

- Login, refresh, logout, current-user endpoints and secure token handling.
- Password hashing and development account bootstrap.
- Active organization selection rules.
- RBAC dependencies and permission matrix.
- Organization profile, member invitations or admin-created memberships, role
  updates, activation/deactivation.
- Auth audit events and rate-limit baseline.
- Next.js login/session shell and protected navigation.
- Flutter login/session shell using secure credential storage.

**Acceptance gate:**

- Web and mobile can authenticate as seeded roles.
- Expired/invalid tokens and inactive memberships are handled predictably.
- Role and tenant boundary tests cover every administration command.
- Secrets are not present in browser/mobile logs or persisted insecurely.

### Phase 03 - Reference Data and Mobile Bootstrap

**Goal:** Let organization admins manage operational catalogs and let mobile
devices cache a consistent tenant-scoped snapshot.

**Scope:**

- CRUD/archive APIs and web screens for drivers, warehouses, projects, items,
  and units.
- Uniqueness, archive, and historical-reference rules.
- Paginated search/filter APIs for web.
- Mobile bootstrap and incremental/full reference sync with watermark.
- Flutter typed local database foundation and catalog repositories.
- Reference-data freshness, refresh, empty, and error states.

**Acceptance gate:**

- Admin changes are visible in web and synchronize to the correct mobile
  organization.
- Archived records disappear from new selection but remain readable in
  historical snapshots.
- Interrupted/full/incremental mobile refresh tests do not corrupt the cache.

### Phase 04 - Offline-First Mobile Pickup Workflow

**Goal:** Deliver the core driver experience from local draft through reliable,
idempotent backend synchronization.

**Scope:**

- Pickup list/history and guided creation flow.
- Warehouse/project/item selection, quantities, condition, notes, timestamps,
  optional GPS/device fields.
- Transactional local drafts and validation.
- Durable sync queue and persisted attempt/error state.
- Connectivity/manual/app-resume sync triggers.
- Submit, idempotent replay, status reconciliation, conflict/permanent failure
  UX.
- Local-to-server event/status display for non-attachment requests.

**Acceptance gate:**

- A request can be created and submitted in airplane mode, survives restart,
  and syncs when connectivity returns.
- Timeout after backend commit does not create a duplicate on retry.
- Validation, auth, retryable, and conflict failures have distinct actionable
  UI states.
- Mobile analysis, unit tests, and critical widget/integration tests pass.

### Phase 05 - Evidence: Photos, Documents, Signature, and Secure Storage

**Goal:** Add durable operational evidence without weakening offline guarantees
or tenant security.

**Scope:**

- Mobile capture/pick flows for photos and documents.
- Signature capture with signer metadata.
- Local file ownership, checksums, previews, removal before submit, and orphan
  cleanup.
- Authenticated multipart or signed upload protocol with resumable/retry-safe
  metadata registration.
- Private MinIO/S3 keys, validation, authorized download/preview.
- Attachment/signature events and request detail rendering.
- Size/count/type limits and user-facing upload progress/errors.

**Acceptance gate:**

- Offline request with evidence survives restart and syncs without duplicate
  files or metadata.
- Unauthorized cross-organization file access is denied.
- Invalid/oversized files fail safely while the request remains recoverable.

### Phase 06 - Web Operations Console and Visual Event Stack

**Goal:** Give warehouse and operations teams a complete operational view of
pickup requests.

**Scope:**

- Responsive operations layout and role-aware navigation.
- Pickup queue with pagination, status/date/warehouse/driver/project/search
  filters.
- Pickup detail with item lines, evidence, business status, mobile metadata,
  and integration summary.
- Visual event stack with deterministic sequence, actor/source, status changes,
  structured detail, filters, and redacted technical context.
- Acknowledge/reject commands with revision checks and audit events.
- Loading, empty, stale, error, and authorization states.

**Acceptance gate:**

- Operator can locate a synced mobile request, inspect all evidence and events,
  and acknowledge/reject it.
- Concurrent stale command receives a clear conflict rather than overwriting.
- Browser-level operations happy path passes.

### Phase 07 - Integration Connections, Outbox Worker, and Trimble Adapter

**Goal:** Deliver pickup records asynchronously through a configurable adapter
with transparent retries.

**Scope:**

- Worker process and robust outbox/delivery claiming.
- Adapter registry and normalized success/error contract.
- Deterministic mock Trimble adapter with configurable outcomes.
- Web integration settings, connection verification, mapping/target settings,
  delivery history, and manual retry.
- Retry/backoff/dead-letter behavior and operational metrics.
- External ID/URL and integration events in web/mobile details.
- Trimble Connect adapter only if official contract and credentials are
  available and verified; otherwise preserve the interface and document the
  exact activation checklist.

**Acceptance gate:**

- Submitted pickup reaches mock adapter asynchronously and records success.
- Retryable failure recovers automatically; permanent/exhausted failure is
  visible and manually retryable.
- Worker restart and duplicate job execution do not create duplicate logical
  deliveries.
- No provider secret or unsafe raw response appears in API, UI, or logs.

### Phase 08 - Reliability, Security, and Observability Hardening

**Goal:** Raise the full vertical slice from demo-quality behavior to a
production-shaped pilot.

**Scope:**

- Correlation IDs, structured logs, metrics, readiness/liveness, worker health.
- Upload/submission/login/retry rate limits.
- Security headers, CORS/CSRF review, token rotation/revocation, secret
  encryption, log redaction.
- Database indexes and query profiling for core lists/timelines.
- Retry/dead-letter operations and recovery documentation.
- Backup/restore and retention runbooks.
- Expanded tenant, permission, migration, failure, and end-to-end tests.

**Acceptance gate:**

- Defined security and failure drills pass.
- Operational dashboards/queries can identify stuck syncs and deliveries.
- Core list/detail endpoints meet an agreed pilot dataset performance budget.
- Fresh deploy, upgrade, backup, and restore procedures are documented/tested.

### Phase 09 - Demo Packaging, Deployment, and Pilot Readiness

**Goal:** Produce a coherent, reproducible client demo and deployment package.

**Scope:**

- Remove remaining obsolete AI-agent artifacts and generated tracked files.
- Final product naming, README, environment templates, seed/demo scripts.
- Production Docker builds and deployment manifests adjusted to actual
  services, migrations, worker, private storage, probes, and secrets.
- Seeded demo scenario with offline request, evidence, reconnection, adapter
  success/failure/retry, and event timeline.
- Compatibility matrix and activation guide for the chosen Trimble product.
- User acceptance checklist and known limitations.

**Acceptance gate:**

- A new environment can be provisioned from documentation.
- Web, backend, worker, PostgreSQL, storage, and mobile demo complete the
  scripted scenario.
- No obsolete service or secret is required.
- Final user acceptance checklist is completed.

## 16. Cross-Phase Definition of Done

A phase is eligible for Codex approval only when:

- implementation stays within the approved phase plan;
- migrations, API behavior, and compatibility implications are explicit;
- changed code follows repository conventions and has focused tests;
- format, lint, type, and relevant test commands were run and reported
  honestly;
- generated artifacts and secrets are not accidentally committed;
- documentation and environment examples match behavior introduced in the
  phase;
- no known high-severity defect remains in the phase scope;
- Cursor reports changed files, behavior, verification, and remaining risks;
- Codex has reviewed the plan, diff, and test evidence;
- the phase is committed as one dedicated commit by Codex;
- development stops for user testing and explicit acceptance.

## 17. Decision Log

Decisions fixed by this master plan:

- Flutter remains the mobile technology.
- Next.js remains the organization/operations web technology.
- FastAPI, PostgreSQL, and S3-compatible storage remain core infrastructure.
- Qdrant and AI/content features are not part of this product.
- Backend is the business source of truth.
- Mobile is offline-first and never depends on live Trimble access.
- `client_request_id` plus backend idempotency prevents duplicate pickups.
- Pickup events and outbox records are transactional and append-only.
- Trimble integration is asynchronous and adapter-based.
- Mock adapter is mandatory; live Trimble adapter depends on verified external
  facts and credentials.
- Every phase ends in a dedicated commit and a user-testing hold.

Open decisions to resolve in the relevant phase, without blocking Phase 01:

- Final product/brand name.
- Exact Trimble product and external object strategy.
- Whether pickup acknowledgment/rejection is required in the pilot workflow.
- GPS requirement and consent policy.
- Attachment limits and retention duration.
- Production identity provider versus built-in pilot authentication.
- Deployment target and secret-management service.
