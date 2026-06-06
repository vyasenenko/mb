---
name: "Phase 01 — Product Foundation and Backend Domain Core"
overview: "Replace the AI-agent backend shell with an Alembic-backed pickup domain foundation, provisional dev tenant context, and atomic idempotent pickup submission APIs. Pickup persistence is independent of integration configuration; delivery/outbox rows are created only when exactly one enabled pickup integration connection exists for the organization."
todos:
  - id: phase01-01-runtime-decouple
    content: "Decouple backend startup from Qdrant/LLM and retire obsolete route registration in app/main.py"
    status: completed
  - id: phase01-02-config-rename
    content: "Rename runtime configuration surfaces in app/config.py, pyproject.toml, .env.example, and docker-compose.yaml"
    status: completed
  - id: phase01-03-backend-layout
    content: "Introduce modular backend package layout for db, core, models, schemas, services, api/v1, and cli"
    status: completed
  - id: phase01-04-alembic-init
    content: "Add Alembic tooling and initial migration for identity, catalog, pickup, integration, and outbox tables with composite org-scoped constraints"
    status: completed
  - id: phase01-05-domain-models
    content: "Implement SQLAlchemy models and enums for organizations, users, catalog, pickup aggregate, events, deliveries, and outbox"
    status: completed
  - id: phase01-06-dev-auth
    content: "Implement provisional development tenant context dependency gated by environment flag"
    status: completed
  - id: phase01-07-error-envelope
    content: "Implement stable API error envelope, exception handlers, and correlation ID middleware"
    status: completed
  - id: phase01-08-pickup-service
    content: "Implement pickup submission service with canonical idempotency, counter-lock concurrency serialization, and transactional side effects"
    status: completed
  - id: phase01-09-pickup-api
    content: "Implement /api/v1/pickup-requests create, detail, by-client-id, and events endpoints with deterministic route ordering"
    status: completed
  - id: phase01-10-seed-command
    content: "Add explicit development seed CLI for primary demo org and separate no-integration demo org without mutating the other"
    status: completed
  - id: phase01-11-docker-worker-shape
    content: "Update Docker Compose to remove Qdrant; define worker package contract behind optional compose profile only"
    status: completed
  - id: phase01-12-tests
    content: "Replace obsolete backend tests with focused migration, submission, idempotency, tenant-isolation, concurrency, counter, and atomic-rollback tests"
    status: completed
  - id: phase01-13-verification
    content: "Document and run non-destructive acceptance verification commands for migrations, seed, API behavior, lint, and tests"
    status: pending
isProject: false
---

# Phase 01 — Product Foundation and Backend Domain Core

## Goal

Replace the inherited AI-agent backend runtime with a migration-backed pickup platform foundation and prove an atomic, tenant-scoped, idempotent pickup submission. A valid submission always persists the pickup request and append-only events. Integration delivery and outbox enqueue are conditional on exactly one enabled pickup integration connection for the organization; pickup persistence must succeed regardless of integration configuration, consistent with `MASTER_PLAN.md` §7.3 and §11.

## Scope

### In scope

- Backend runtime decoupling from Qdrant, LangGraph, and LLM startup.
- Removal of obsolete backend route registration (`chat`, `conversations`, `upload`) from the active FastAPI app.
- Modular backend layout for identity, organizations, catalog, pickups, integrations, and shared infrastructure.
- Alembic introduction and initial schema migration that **coexists** with any legacy `conversations` / `messages` tables.
- SQLAlchemy domain models for all Phase 01 tables, including attachment/signature schema stubs for later phases.
- Composite org-scoped database constraints on **both sides** of parent/child relationships.
- Provisional **development-only** authenticated tenant context sufficient to exercise tenant-scoped APIs.
- Versioned pickup APIs under `/api/v1`:
  - `POST /api/v1/pickup-requests`
  - `GET /api/v1/pickup-requests/by-client-id/{client_request_id}`
  - `GET /api/v1/pickup-requests/{id}`
  - `GET /api/v1/pickup-requests/{id}/events`
- Idempotency keyed by `organization_id + client_request_id` with typed `409` payload mismatch.
- Transactional creation of submitted request and ordered events; conditional creation of `integration_deliveries` and `outbox_messages` only when an enabled pickup integration connection exists.
- Explicit development seed command seeding two independent demo organizations.
- Replacement of `backend/tests/test_tools.py` with focused domain/API tests.
- Docker Compose update: remove Qdrant; keep backend/PostgreSQL/MinIO; define worker package contract without a default running worker.
- Runtime-facing rename of backend product configuration and environment examples.

### Out of scope

- Production authentication, refresh tokens, password hashing hardening, rate limits, and secure session storage (**Phase 02**).
- Mobile UI, Flutter local database, and sync queue (**Phase 04**).
- Next.js operations portal, reference-data admin screens, and event stack UI (**Phase 03/06**).
- Real attachment/signature upload, storage authorization, checksum validation, and MinIO object lifecycle (**Phase 05**).
- Live outbox worker claiming, adapter registry execution, retry/backoff, and mock/Trimble adapter calls (**Phase 07**).
- Real Trimble Connect integration and credential encryption (**Phase 07+**).
- Full README/k8s/mobile cleanup, generated-file untracking, and demo packaging (**Phase 09**).
- Acknowledge/reject commands, mobile bootstrap, and reference-data CRUD APIs.
- Metrics, structured logging hardening, and production observability (**Phase 08**).

## Current-State Findings

Grounded inspection of the workflow worktree at `codex/pickup-platform`:

| Area | Current state | Relevant symbols/paths |
|------|---------------|------------------------|
| FastAPI entry | AI-agent product title, Qdrant + `create_all` startup, duplicate router registration | `backend/app/main.py` — `lifespan()`, `init_vector_store()`, duplicate `conversations_router` on lines 47–49 |
| Configuration | LLM, Qdrant, LangSmith, ElevenLabs, public S3 assumptions | `backend/app/config.py` — `Settings` with `anthropic_api_key`, `qdrant_host`, `s3_public_url`, `postgres_db="agent_db"` |
| Database layer | Conversation/message models only; schema via `create_all` | `backend/app/memory/database.py` — `Conversation`, `Message`, `init_db()`, `get_session()` |
| Vector memory | Qdrant collection bootstrap on startup | `backend/app/memory/vector_store.py` — `init_vector_store()` |
| Active routes | Chat SSE, conversations CRUD, public upload | `backend/app/api/chat.py`, `conversations.py`, `upload.py` |
| Agent runtime | LangGraph ReAct graph and tools | `backend/app/agent/*`, `backend/app/tools/*` |
| API schemas | Chat/conversation models only | `backend/app/schemas.py` — `MessageRequest`, `ConversationInfo`, `HealthResponse` |
| Storage service | Public URL upload helpers for media | `backend/app/services/storage.py` — `upload_file()`, `get_public_url()` |
| Tests | Agent tool smoke tests only | `backend/tests/test_tools.py` |
| Dependencies | LangChain, LangGraph, Qdrant pinned | `backend/pyproject.toml` |
| Docker topology | Backend depends on Qdrant; hot-reload mount | `docker-compose.yaml` — `qdrant` service, `QDRANT_HOST`, `depends_on.qdrant` |
| Env template | AI-agent variables | `.env.example` |
| Frontend/mobile | Obsolete chat/content shells; untouched in this phase | `frontend/src/components/Chat.tsx`, `mobile/lib/screens/chat_screen.dart` |
| Migrations | None; Alembic absent | no `alembic/` directory |
| Worker | No worker process or module | none |

### Repository risks relevant to Phase 01

1. `init_db()` + `create_all` will fight Alembic if both remain enabled.
2. Existing local Postgres volumes may contain legacy `conversations` / `messages` tables; Phase 01 migration must not require their removal.
3. Obsolete backend modules remain importable until routers and lifespan references are removed.
4. `backend/Dockerfile` installs FFmpeg/fonts for media generation; not blocking, but increases image size.
5. No API error envelope, tenancy guard, correlation ID handling, or org-scoped DB constraints exist today.

## Architecture

### Target backend module layout

```text
backend/
  alembic.ini
  alembic/
    env.py
    versions/001_initial_pickup_schema.py
  app/
    main.py
    config.py
    db/
      base.py
      session.py
    core/
      enums.py
      errors.py
      middleware.py
      dependencies.py
      dev_auth.py
    models/
      identity.py
      catalog.py
      pickup.py
      integration.py
      outbox.py
    schemas/
      common.py
      errors.py
      pickup.py
    services/
      idempotency.py
      request_numbers.py
      pickup_submission.py
      pickup_queries.py
      integration_connections.py
      event_source.py
    api/
      health.py
      v1/
        router.py
        pickup_requests.py
    cli/
      seed.py
    worker/
      __main__.py
  tests/
    conftest.py
    test_migrations.py
    test_pickup_submission.py
    test_pickup_idempotency.py
    test_pickup_concurrency.py
    test_pickup_transaction_rollback.py
    test_tenant_isolation.py
    fixtures/
      pickup_submit.json
```

### Incremental retirement strategy

Do **not** delete every obsolete file in Phase 01. Stop wiring them into runtime first:

- Remove imports/registrations from `app/main.py`.
- Remove `init_vector_store()` and `create_all` startup path.
- Leave `backend/app/agent/`, `tools/`, `memory/vector_store.py`, and media services unreferenced until Phase 09 cleanup.
- Keep `backend/app/services/storage.py` in place but unused by Phase 01 APIs.

### Request path (Phase 01)

```text
Client (curl/tests)
  -> dev auth dependency resolves {user, organization, role, actor_type}
  -> POST /api/v1/pickup-requests
  -> pickup_submission service
       validate request body
       compute canonical idempotency fingerprint
       begin outer DB transaction:
         optional pre-read by (organization_id, client_request_id)
         lock_counter_row_for_update(org_id):
           INSERT organization_request_counters ON CONFLICT DO NOTHING
           SELECT ... FOR UPDATE
         re-read pickup_requests by (organization_id, client_request_id)
         if existing:
           fingerprint compare; match -> 200 payload; mismatch -> 409
           commit without counter increment
         else:
           increment counter once; build request_number
           insert pickup_requests (request_number NOT NULL)
           insert pickup_request_items
           insert pickup_events (server-derived source)
           lookup enabled pickup integration connection (0 or 1 row)
           if connection exists:
             insert integration_deliveries + outbox_messages
           else:
             insert integration.not_configured event only
         commit
  -> response with server id, request number, statuses, revision, timestamps
```

**Throughput tradeoff:** submission serialization is per organization via the counter-row lock. This is acceptable for Phase 01 MVP correctness. `UNIQUE (organization_id, client_request_id)` remains defense-in-depth against duplicate rows if a future implementation relaxes locking.

### Status vocabularies (persisted now, fully exercised later)

| Concept | Phase 01 values used |
|---------|----------------------|
| Pickup business status | `submitted` on create |
| Integration delivery status | `pending` when delivery row created; response `integration_status=not_configured` when no enabled connection |
| Outbox processing | row created only when delivery row created; no worker consumption in this phase |

## Data Contracts

### Shared column conventions

All organization-owned mutable tables include:

- `id UUID PK`
- `organization_id UUID FK -> organizations.id`
- `created_at TIMESTAMPTZ NOT NULL`
- `updated_at TIMESTAMPTZ NOT NULL`
- `archived_at TIMESTAMPTZ NULL` where soft-archive applies

### Required parent composite uniqueness

Every table referenced as a composite parent exposes:

```sql
UNIQUE (id, organization_id)
```

Required on:

- `organizations` is root; children reference `organizations.id` directly.
- `organization_memberships`
- `driver_profiles`
- `warehouses`
- `projects`
- `items`
- `pickup_requests`
- `integration_connections`

### Composite org-scoped reference constraints

Phase 01 denormalizes `organization_id` onto child rows and uses composite FKs on both sides where applicable.

| Child table | Composite FK |
|-------------|--------------|
| `organization_memberships` | `(organization_id)` -> `organizations(id)`; membership cannot point across org via service + `user_id` lookup |
| `driver_profiles` | `(membership_id, organization_id) -> organization_memberships(id, organization_id)` |
| `pickup_requests` | `(driver_profile_id, organization_id) -> driver_profiles(id, organization_id)` |
| `pickup_requests` | `(warehouse_id, organization_id) -> warehouses(id, organization_id)` |
| `pickup_requests` | `(project_id, organization_id) -> projects(id, organization_id)` when `project_id IS NOT NULL` |
| `pickup_request_items` | `(pickup_request_id, organization_id) -> pickup_requests(id, organization_id)` |
| `pickup_request_items` | `(item_id, organization_id) -> items(id, organization_id)` |
| `pickup_events` | `(pickup_request_id, organization_id) -> pickup_requests(id, organization_id)` |
| `pickup_attachments` | `(pickup_request_id, organization_id) -> pickup_requests(id, organization_id)` |
| `pickup_signatures` | `(pickup_request_id, organization_id) -> pickup_requests(id, organization_id)` |
| `integration_deliveries` | `(pickup_request_id, organization_id) -> pickup_requests(id, organization_id)` |
| `integration_deliveries` | `(integration_connection_id, organization_id) -> integration_connections(id, organization_id)` |
| `outbox_messages` | `(organization_id)` explicit tenant column; `aggregate_id` typed in service; no cross-org aggregate insert |

`organization_memberships` also requires `UNIQUE (id, organization_id)` to serve as composite parent for `driver_profiles`.

Service-layer validation remains for active/archived checks; DB constraints prevent cross-tenant reference attachment even if service code regresses.

### Organization request counter initialization

`organization_request_counters` rows must exist for every organization that can submit pickups.

**Seed responsibility:** when seed (or any organization creation path in Phase 01) upserts an `organizations` row, it also upserts:

```sql
INSERT INTO organization_request_counters (organization_id, last_number)
VALUES (:org_id, 0)
ON CONFLICT (organization_id) DO NOTHING;
```

**Runtime lock helper** in `app/services/request_numbers.py`:

```python
async def lock_counter_row_for_update(org_id: UUID) -> OrganizationRequestCounter:
    await session.execute(
        insert(OrganizationRequestCounter)
        .values(organization_id=org_id, last_number=0)
        .on_conflict_do_nothing(index_elements=["organization_id"])
    )
    counter = await session.execute(
        select(OrganizationRequestCounter)
        .where(OrganizationRequestCounter.organization_id == org_id)
        .with_for_update()
    )
    return counter.scalar_one()
```

This pattern is race-safe: two first submissions for the same organization cannot abort on counter-row creation because `INSERT ... ON CONFLICT DO NOTHING` is safe under concurrency and the subsequent `SELECT ... FOR UPDATE` serializes contenders.

### Integration connection selection

`integration_connections` includes:

- `purpose VARCHAR NOT NULL DEFAULT 'pickup_delivery'`
- `is_enabled BOOLEAN NOT NULL`
- `provider`, `adapter_type`, `settings JSONB`, `status`

**Phase 01 rule:** at most one enabled pickup integration per organization, enforced by DB:

```sql
CREATE UNIQUE INDEX uq_integration_connections_one_enabled_pickup
ON integration_connections (organization_id)
WHERE is_enabled = TRUE AND purpose = 'pickup_delivery';
```

Lookup in submission service:

```sql
SELECT id, adapter_type, provider
FROM integration_connections
WHERE organization_id = :org_id
  AND purpose = 'pickup_delivery'
  AND is_enabled = TRUE;
```

- `0 rows` -> `integration.not_configured`; no delivery/outbox.
- `1 row` -> create delivery/outbox for that connection.
- `>1 rows` must be impossible given the partial unique index; if ever encountered, fail closed with `500 integration.configuration_invalid` and log.

No arbitrary row selection.

### Tables created in migration `001_initial_pickup_schema`

Migration creates only pickup-domain tables. It does **not** drop or alter legacy `conversations` / `messages`.

#### Identity and tenancy

- `organizations` — `name`, `slug UNIQUE`, `timezone`, `default_locale`, `settings JSONB`
- `users` — `email UNIQUE`, `password_hash`, `display_name`, `is_active`
- `organization_memberships` — `organization_id`, `user_id`, `role`, `is_active`, `UNIQUE (organization_id, user_id)`, `UNIQUE (id, organization_id)`
- `driver_profiles` — `organization_id`, `membership_id`, `employee_ref`, `phone`, `license_metadata JSONB`, `UNIQUE (id, organization_id)`, composite FK to membership

#### Reference data

- `warehouses`, `projects`, `items` — org-scoped codes/SKUs plus `UNIQUE (id, organization_id)`
- `reference_catalog_versions` — `organization_id UNIQUE`, `version BIGINT`, `updated_at`

#### Pickup aggregate

- `pickup_requests` — includes `request_number NOT NULL`, `idempotency_fingerprint`, snapshots, metadata, `UNIQUE (organization_id, client_request_id)`, `UNIQUE (organization_id, request_number)`, `UNIQUE (id, organization_id)`
- `pickup_request_items` — denormalized `organization_id`, line snapshots, composite FKs to request and item
- `pickup_attachments`, `pickup_signatures` — schema stubs with `organization_id` and composite FK to `pickup_requests`

#### Events, integration, outbox

- `pickup_events` — `organization_id`, `pickup_request_id`, `sequence`, actor/source fields, composite FK to request
- `integration_connections` — `purpose`, partial unique index for one enabled pickup connection
- `integration_deliveries` — `organization_id`, composite FKs to request and connection
- `outbox_messages` — `organization_id`, queue metadata, payload JSONB
- `organization_request_counters` — `organization_id PK`, `last_number BIGINT NOT NULL DEFAULT 0`

### Timestamp semantics

| Field | Source | Trust model |
|-------|--------|---------------|
| `occurred_at` | Client-supplied | Normalized UTC; included in idempotency fingerprint |
| `submitted_at` | **Server-assigned** | `now()` at successful persistence; excluded from fingerprint |
| `created_at` / `updated_at` | Server | Row lifecycle timestamps |

Request body does **not** accept `submitted_at`. Offline origin timing may appear in `device_metadata.client_submitted_at` and is included via metadata canonicalization.

## API Contracts

### Error envelope (all `/api/v1` endpoints)

```json
{
  "error": {
    "code": "pickup.idempotency_payload_mismatch",
    "message": "A pickup with this client request ID already exists with different data.",
    "details": {},
    "correlation_id": "uuid"
  }
}
```

### Tenant access policy (deterministic)

| Situation | HTTP | Code |
|-----------|------|------|
| Missing/invalid dev credentials | `401` | `auth.dev_credentials_invalid` |
| Valid user but inactive membership or unknown `X-Organization-Id` | `403` | `auth.organization_forbidden` |
| Resource exists but belongs to another organization | `404` | `pickup.not_found` |
| Resource does not exist at all | `404` | `pickup.not_found` |

### Provisional development auth contract

Environment-gated only; must refuse when `DEV_AUTH_ENABLED=false`.

```http
Authorization: Bearer dev:<user_email>
X-Organization-Id: <organization_uuid>   # required when user has multiple memberships
```

Resolved context:

```python
@dataclass
class RequestContext:
    user_id: UUID
    organization_id: UUID
    role: str
    actor_type: str
    correlation_id: UUID
```

### Event source derivation

`pickup_events.source` is **server-derived** from authenticated actor role:

| Role | `source` |
|------|----------|
| `driver` | `mobile` |
| `operator`, `organization_admin`, `auditor` | `web` |
| system-generated side effects in submission service | `system` |

### Route registration order

Register static path before parameterized path; all IDs use `UUID` converters:

```python
@router.get("/pickup-requests/by-client-id/{client_request_id}")
@router.get("/pickup-requests/{pickup_request_id}")
@router.get("/pickup-requests/{pickup_request_id}/events")
```

### `POST /api/v1/pickup-requests`

Headers:

- `Authorization` (dev bearer)
- `Idempotency-Key: <client_request_id>` required; must equal body `client_request_id` or `422`

Validation rules:

- `items` must contain at least one line.
- Reject duplicate `client_line_id` within request -> `422 pickup.duplicate_client_line_id`.
- Reference IDs must be active and same-organization.
- `quantity > 0`.
- `occurred_at` required, ISO 8601 UTC.

Success `201` includes server-assigned `submitted_at`.

### Idempotency fingerprint contract

Implemented in `app/services/idempotency.py` as SHA-256 over canonical JSON.

**Included client-controlled semantic fields:**

- `client_request_id`
- `driver_profile_id`, `warehouse_id`, `project_id`
- `notes`, `occurred_at`, `offline_created`
- `gps_metadata`, `device_metadata`
- `items` after canonicalization

**Excluded:** `submitted_at`, server IDs, statuses, revisions, actor/source.

#### Canonicalization rules

| Type | Rule |
|------|------|
| Timestamps | Parse to UTC; serialize `YYYY-MM-DDTHH:MM:SS.ffffffZ` |
| Null vs omitted | Normalize to JSON `null` |
| Strings | Trim; empty -> `null` |
| Decimals | `Decimal` quantize 6 dp; strip trailing zeros |
| JSON maps | Recursively sort keys lexicographically |
| Items ordering | Sort by `client_line_id` before hashing |
| Duplicate lines | Rejected before fingerprinting |

### Idempotency and concurrency behavior

| Case | HTTP | Result |
|------|------|--------|
| First valid submit | `201` | Creates pickup + events; delivery/outbox only if enabled connection exists |
| Exact replay | `200` | Returns existing aggregate; no new rows; counter unchanged |
| Same key, different fingerprint | `409` | `pickup.idempotency_payload_mismatch` |
| Concurrent duplicate submit | `201` or `200` | Serialized by counter lock; exactly one pickup row |

#### Executable concurrent-submit algorithm (chosen for Phase 01)

`request_number` is `NOT NULL`; therefore request number allocation and parent insert occur together after the org counter lock, never via a parent insert that precedes number assignment.

**Algorithm in `submit_pickup_request()`:**

```python
async with session.begin():  # outer transaction
    # 1. Optional fast pre-read without lock (non-authoritative)
    existing = await find_by_client_id(org_id, client_request_id)
    if existing:
        return compare_fingerprint_and_build_response(existing)

    # 2. Serialize per-organization submissions (race-safe counter init)
    counter = await lock_counter_row_for_update(org_id)
    # lock_counter_row_for_update:
    #   INSERT ... ON CONFLICT (organization_id) DO NOTHING
    #   SELECT ... FOR UPDATE

    # 3. Authoritative re-read after lock
    existing = await find_by_client_id(org_id, client_request_id)
    if existing:
        return compare_fingerprint_and_build_response(existing)  # no counter increment

    # 4. New submission path
    counter.last_number += 1
    request_number = format_request_number(counter.last_number)

    pickup = insert_pickup_requests(
        organization_id=org_id,
        client_request_id=client_request_id,
        request_number=request_number,
        idempotency_fingerprint=fingerprint,
        submitted_at=now_utc(),
        ...
    )
    insert_pickup_request_items(...)
    insert_pickup_events(...)
    connection = await get_enabled_pickup_connection(org_id)
    if connection:
        insert_integration_delivery_and_outbox(...)
    else:
        insert_integration_not_configured_event(...)

    # 5. commit releases lock and persists counter increment atomically
```

**Properties:**

- Loser of a concurrent race blocks on step 2 until winner commits; step 3 then returns existing row without incrementing counter.
- Counter increments **exactly once** per successful new pickup per organization.
- `UNIQUE (organization_id, client_request_id)` remains defense-in-depth; service should not rely on catching `IntegrityError` in the same transaction.
- **Request-number gap semantics:** counter increment and pickup insert share one PostgreSQL transaction. Any failure before commit rolls back the increment together with all pickup-side effects. Rolled-back submissions therefore produce **no request-number gap**. Gaps appear only after a successful commit allocates a number; skipped integers from later business rules are out of scope for Phase 01.

**Not used in Phase 01:** `INSERT ... ON CONFLICT DO NOTHING` as the primary pickup-request concurrency strategy (it is used only for counter-row initialization).

### Integration configuration behavior

| Org state on submit | Persisted result | Response `integration_status` |
|---------------------|------------------|-------------------------------|
| No enabled `purpose='pickup_delivery'` connection | Pickup + items + `pickup.submitted` + `integration.not_configured`; no delivery/outbox | `not_configured` |
| Exactly one enabled pickup connection | Above plus `integration.delivery_enqueued`, one `integration_deliveries` (`pending`), one `outbox_messages` | `pending` |

### Read endpoints

- `GET /api/v1/pickup-requests/{id}` — org-scoped; foreign/missing -> `404 pickup.not_found`
- `GET /api/v1/pickup-requests/by-client-id/{client_request_id}` — same
- `GET /api/v1/pickup-requests/{id}/events` — ordered by `sequence`; foreign/missing -> `404`

### Events written on successful first submission

Always:

1. `pickup.submitted` — actor from auth context; server-derived `source`; `new_status=submitted`

Then exactly one of:

- `integration.delivery_enqueued` — when enabled connection exists
- `integration.not_configured` — when none exists

## Development Seed Contract

```bash
cd backend
python -m app.cli.seed                 # seeds primary org only
python -m app.cli.seed --all-demos     # seeds both orgs idempotently
python -m app.cli.seed --org demo-logistics-no-integration
```

### Primary demo organization (integration enabled)

| Field | Value |
|-------|-------|
| Slug | `demo-logistics` |
| Users | `admin@demo.local`, `operator@demo.local`, `driver@demo.local` |
| Catalog | `WH-01`, `JOB-100`, `SKU-001..003` |
| Integration | one enabled `purpose='pickup_delivery'` mock connection |
| Counter row | `organization_request_counters.last_number = 0` upserted |

### Separate no-integration demo organization (non-destructive)

| Field | Value |
|-------|-------|
| Slug | `demo-logistics-no-integration` |
| Users | `admin+noint@demo.local`, `driver+noint@demo.local` |
| Catalog | separate warehouse/project/items codes for this org |
| Integration | **no** enabled pickup connection row |
| Counter row | `organization_request_counters.last_number = 0` upserted |

**Idempotency rules:**

- Upsert by organization `slug` and user `email`; never disable or mutate the other org when seeding one slug.
- `python -m app.cli.seed` without flags upserts **only** `demo-logistics`.
- `python -m app.cli.seed --all-demos` upserts both orgs independently.
- Running no-integration seed after primary seed leaves primary org connection enabled.

CLI prints auth examples and organization UUIDs for both orgs when seeded.

## Ordered Implementation Steps

### Step 1 — Runtime decouple and router cleanup

**Files:** `backend/app/main.py`

### Step 2 — Configuration rename and dependency trim

**Files:** `backend/app/config.py`, `backend/pyproject.toml`, `.env.example`

### Step 3 — Database package extraction

**Files:** `backend/app/db/base.py`, `backend/app/db/session.py`

### Step 4 — Alembic bootstrap

**Files:** `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/001_initial_pickup_schema.py`

- All composite `UNIQUE (id, organization_id)` parents.
- All composite FKs on both sides listed above.
- Partial unique index for one enabled pickup integration per org.
- Downgrade drops only pickup-domain tables created by `001`.

### Step 5 — Domain models and enums

**Files:** `backend/app/models/*.py`, `backend/app/core/enums.py`

### Step 6 — Error envelope and middleware

**Files:** `backend/app/core/errors.py`, `backend/app/core/middleware.py`, `backend/app/schemas/errors.py`, `backend/app/main.py`

### Step 7 — Provisional dev auth

**Files:** `backend/app/core/dev_auth.py`, `backend/app/core/dependencies.py`, `backend/app/services/event_source.py`

### Step 8 — Domain services

**Files:** `backend/app/services/idempotency.py`, `request_numbers.py`, `pickup_submission.py`, `pickup_queries.py`, `integration_connections.py`

- Implement counter-lock concurrency algorithm exactly as specified.
- Implement `lock_counter_row_for_update()` with `INSERT ... ON CONFLICT DO NOTHING` then `SELECT ... FOR UPDATE`.
- Implement deterministic enabled-connection lookup.

### Step 9 — Pydantic schemas and API routes

**Files:** `backend/app/schemas/pickup.py`, `backend/app/api/v1/router.py`, `backend/app/api/v1/pickup_requests.py`

### Step 10 — Seed CLI

**Files:** `backend/app/cli/seed.py`

- Independent upsert for `demo-logistics` and `demo-logistics-no-integration`.
- Upsert `organization_request_counters` row for every seeded organization.
- Flags: default primary only, `--all-demos`, `--org <slug>`.

### Step 11 — Docker Compose and worker contract

**Files:** `docker-compose.yaml`, `backend/app/worker/__main__.py`, optional `backend/scripts/dev-entrypoint.sh`

- Remove `qdrant` from default compose.
- No worker in default profile; optional `worker-dev` profile exits `1` immediately.
- Backend command: `alembic upgrade head && uvicorn ...` without data destruction.

### Step 12 — Health endpoint alignment

**Files:** `backend/app/api/health.py`, `backend/app/schemas/common.py`

### Step 13 — Tests and obsolete test removal

**Files:** replace `backend/tests/test_tools.py` with modules listed below.

## Migrations, Compatibility, Rollout, Rollback

### Normal rollout (non-destructive)

```bash
docker compose up --build -d postgres
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend python -m app.cli.seed --all-demos
docker compose up -d backend minio
```

Legacy `conversations` / `messages` tables remain untouched.

### Compatibility notes

- Database name may remain `agent_db`.
- Pickup tables coexist with legacy AI tables.
- Frontend/mobile unchanged until later phases.

### Optional local-only recovery (destructive, never default)

```bash
docker compose down -v   # wipes local volumes only; never CI/acceptance
```

### Rollback

- **Code:** revert phase commit (Codex-managed).
- **Schema/data:** `alembic downgrade base` drops **all pickup-domain tables and data** created by `001`. This is **destructive to pickup data**.
  - Safe only in disposable `pickup_test` and intentional local dev databases.
  - For shared, staging, or any environment with data to keep: take a PostgreSQL backup/snapshot **before** downgrade; restore from backup rather than assuming reversible migration.
  - Downgrade does not remove legacy `conversations` / `messages` tables.
- Routine rollback in non-disposable environments is **backup + code revert**, not blind downgrade.

## Tests

### Deterministic test database setup

**Single supported approach:** dedicated database `pickup_test` on the same Postgres instance.

**Files:** `backend/tests/conftest.py`

**Rules:**

- `POSTGRES_DB=pickup_test` set in `conftest.py` for pytest only.
- Session fixture creates `pickup_test` if missing via maintenance connection to `postgres`.
- Session fixture runs `alembic upgrade head` once.
- Function fixture truncates pickup-domain tables in dependency order (`RESTART IDENTITY CASCADE`).
- No ORM `create_all`.

**Exact commands:**

```bash
cd backend
export POSTGRES_HOST=localhost POSTGRES_PORT=5432 POSTGRES_USER=agent POSTGRES_PASSWORD=devpassword
python -m pip install -e ".[dev]"
pytest -q
```

### Required test modules

| Test file | Cases |
|-----------|-------|
| `test_migrations.py` | `upgrade head` on empty `pickup_test`; `downgrade base` then `upgrade head` succeeds for pickup schema only; legacy tables not required |
| `test_pickup_submission.py` | enabled-connection org creates request/items/events/delivery/outbox; no-integration org creates request/events only with `integration_status=not_configured` |
| `test_pickup_idempotency.py` | replay `200`; mismatch `409`; canonicalization cases |
| `test_pickup_concurrency.py` | parallel same `client_request_id` -> one pickup row; loser `200`; `organization_request_counters.last_number` incremented once; parallel first-submit for new org does not fail on counter creation |
| `test_pickup_transaction_rollback.py` | injected failure after counter increment and insert path -> zero rows in pickup/items/events/deliveries/outbox; `organization_request_counters.last_number` unchanged |
| `test_tenant_isolation.py` | foreign-org reads -> `404`; invalid org context -> `403` |

### Additional edge-case tests

- Missing/mismatched `Idempotency-Key` -> `422`
- Duplicate `client_line_id` -> `422`
- Cross-org composite FK violations mapped to safe client error
- Route order regression for `/by-client-id/{uuid}`
- Event `source` server-derived
- `submitted_at` absent from request body, set server-side
- Partial unique index prevents two enabled pickup connections for one org

### Obsolete tests

Remove/replace `backend/tests/test_tools.py`.

## Verification Commands

Non-destructive acceptance sequence:

```bash
cd backend
python -m pip install -e ".[dev]"
ruff check app tests
ruff format --check app tests
export POSTGRES_HOST=localhost POSTGRES_PORT=5432 POSTGRES_USER=agent POSTGRES_PASSWORD=devpassword
pytest -q

cd ..
docker compose up --build -d postgres
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend python -m app.cli.seed --all-demos
docker compose up -d backend

# Primary org: integration enabled (use printed ORG_ID for demo-logistics)
curl -s -X POST http://localhost:8000/api/v1/pickup-requests \
  -H "Authorization: Bearer dev:driver@demo.local" \
  -H "X-Organization-Id: <DEMO_LOGISTICS_ORG_ID>" \
  -H "Idempotency-Key: <CLIENT_REQUEST_ID>" \
  -H "Content-Type: application/json" \
  -d @backend/tests/fixtures/pickup_submit.json

# Separate no-integration org (use printed ORG_ID and driver+noint@demo.local)
curl -s -X POST http://localhost:8000/api/v1/pickup-requests \
  -H "Authorization: Bearer dev:driver+noint@demo.local" \
  -H "X-Organization-Id: <DEMO_NO_INTEGRATION_ORG_ID>" \
  -H "Idempotency-Key: <OTHER_CLIENT_REQUEST_ID>" \
  -H "Content-Type: application/json" \
  -d @backend/tests/fixtures/pickup_submit.json
```

Expect second response `integration_status=not_configured` with no delivery/outbox rows. Primary org remains unchanged after seeding both.

## Acceptance Criteria

Phase 01 is accepted when all are true:

1. `alembic upgrade head` succeeds on empty `pickup_test`; `downgrade base` + `upgrade head` cycle succeeds for pickup schema only.
2. `python -m app.cli.seed --all-demos` upserts both orgs independently without mutating the other's integration state; each org has a counter row.
3. Enabled-connection org: valid submit creates exactly one pickup, ordered events, one delivery, one outbox atomically.
4. `demo-logistics-no-integration` org: valid submit creates pickup and `integration.not_configured` only; no delivery/outbox.
5. Replay returns existing pickup (`200`) without counter increment or duplicate rows.
6. Fingerprint mismatch returns `409 pickup.idempotency_payload_mismatch`.
7. Concurrent duplicate submits produce one pickup; counter increments once; loser returns existing winner.
8. Injected mid-transaction failure commits zero pickup/delivery/outbox rows and leaves `organization_request_counters.last_number` unchanged.
9. Foreign-org reads -> `404`; invalid org context -> `403`.
10. `/by-client-id/{uuid}` routing is deterministic.
11. `submitted_at` server-assigned; fingerprint canonicalization complete.
12. `pickup_events.source` server-derived.
13. At most one enabled pickup integration per org enforced by DB constraint.
14. Composite org ownership constraints exist on both sides for items, events, deliveries, attachments, signatures, and driver membership linkage.
15. Backend starts without Qdrant; default compose has no `qdrant` and no running worker.
16. `ruff check` and `pytest -q` pass; obsolete tool tests removed.
17. OpenAPI shows pickup `/api/v1` routes only; no active chat/conversation/upload routes.

## Risks and Edge Cases

| Risk | Mitigation |
|------|------------|
| `create_all` vs Alembic | Remove `create_all` from startup; migrations only |
| Legacy tables coexist | `001` creates new tables only |
| Per-org submission throughput | Counter-row `FOR UPDATE` serializes submits per org; acceptable MVP tradeoff documented |
| Counter row missing on first submit | Seed upserts counter per org; runtime `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` |
| Rolled-back submit leaves gap | Counter increment is transactional; rollback reverts increment; test asserts unchanged `last_number` |
| Duplicate `client_request_id` | Counter-lock re-read + unique constraint defense |
| Fingerprint false conflicts | Canonical JSON rules |
| Cross-org references | Composite FKs on both parent and child sides |
| Foreign resource leak | `404` on foreign-owned reads |
| Multiple enabled integrations | Partial unique index + fail-closed service check |
| Seed cross-org mutation | Separate slugs/users; independent upserts |
| Worker mistaken as processor | Not in default compose; `worker-dev` exits `1` |
| Downgrade data loss | Explicit warning: backup required outside disposable environments |
| Destructive reset as normal path | `docker compose down -v` optional only |

## Stable Todo Index

| ID | Summary |
|----|---------|
| `phase01-01-runtime-decouple` | Remove Qdrant/LLM startup and obsolete routers |
| `phase01-02-config-rename` | Pickup runtime config/env/project metadata |
| `phase01-03-backend-layout` | New modular package structure |
| `phase01-04-alembic-init` | Alembic + composite org constraints + partial unique integration index |
| `phase01-05-domain-models` | SQLAlchemy models and enums |
| `phase01-06-dev-auth` | Provisional tenant context dependency |
| `phase01-07-error-envelope` | Standard error envelope + correlation ID |
| `phase01-08-pickup-service` | Counter-lock submit algorithm + canonical idempotency |
| `phase01-09-pickup-api` | `/api/v1/pickup-requests*` routes with ordered paths |
| `phase01-10-seed-command` | Primary and no-integration demo orgs seeded independently |
| `phase01-11-docker-worker-shape` | Compose without Qdrant; worker contract behind optional profile |
| `phase01-12-tests` | Migration cycle, concurrency counter, rollback, tenant 403/404 tests |
| `phase01-13-verification` | Non-destructive acceptance commands |
