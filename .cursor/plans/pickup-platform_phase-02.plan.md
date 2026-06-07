---
name: "Phase 02 — Authentication, Membership, and Organization Administration"
overview: "Replace provisional dev auth on protected paths with org-bound JWT access/refresh sessions (sid-linked), RBAC, organization administration, auth audit events, and atomic Postgres rate-limit baseline. Deliver Next.js and Flutter login/session shells with secure token handling, deterministic resolver precedence, and honest mobile scaffolding while preserving Phase 01 pickup idempotency and dev/demo seed usability."
todos:
  - id: phase02-01-auth-config
    content: "Add JWT, password, cookie, CSRF, rate-limit, and production startup validation settings to app/config.py and .env.example"
    status: completed
  - id: phase02-02-migration-auth
    content: "Add Alembic 002 for org-bound refresh sessions, membership composite FK, auth audit events, invitations, rate-limit buckets with exact constraints and indexes"
    status: completed
  - id: phase02-03-password-security
    content: "Implement bcrypt password hashing and dev-only demo identity hash upgrade gated by explicit flag and allowlist"
    status: completed
  - id: phase02-04-token-service
    content: "Implement pinned JWT access tokens with sid claim, opaque refresh rotation with SELECT FOR UPDATE, grace already-rotated policy, and web-only session-bound CSRF"
    status: completed
  - id: phase02-05-auth-context-rbac
    content: "Replace dev-only dependency with deterministic auth resolver and permission matrix dependencies"
    status: completed
  - id: phase02-06-auth-api
    content: "Implement /api/v1/auth/login, refresh, logout, select-organization and GET /api/v1/me with explicit cookie/body contracts and sid binding"
    status: completed
  - id: phase02-07-org-admin-api
    content: "Implement organization profile and secure membership/invitation administration endpoints with RBAC"
    status: completed
  - id: phase02-08-auth-audit-rate-limit
    content: "Add strict audit transaction semantics and atomic Postgres rate limiting with trusted-proxy rules and test reset"
    status: completed
  - id: phase02-09-seed-migration
    content: "Update seed CLI with bcrypt demo passwords, --print-context JSON, and allowlisted hash upgrade only"
    status: completed
  - id: phase02-10-pickup-auth-compat
    content: "Wire pickup endpoints to unified auth; enforce pickup.submit matrix; preserve dev auth behind flag"
    status: completed
  - id: phase02-11-web-auth-shell
    content: "Build Next.js login, session-presence cookie UX, bootstrap refresh, protected navigation, org admin shell"
    status: completed
  - id: phase02-12-mobile-auth-shell
    content: "Add Android/iOS scaffolding, Flutter login, secure storage, token refresh single-flight, and protected home shell"
    status: completed
  - id: phase02-13-tests
    content: "Add backend auth/RBAC/tenant tests plus automated web/mobile session, CSRF, route-gating, sid/select-org, and persistence tests"
    status: completed
  - id: phase02-14-verification
    content: "Document and run acceptance verification with deterministic seeded IDs and Idempotency-Key parity"
    status: completed
isProject: false
---

# Phase 02 — Authentication, Membership, and Organization Administration

## Goal

Provide secure organization context and role-controlled administration for web and mobile clients. Replace provisional `Bearer dev:<email>` authentication on protected production paths with password login, short-lived access tokens carrying refresh-session identity (`sid`), org-bound rotating refresh tokens with revocation, and backend-enforced RBAC — while preserving Phase 01 pickup submission idempotency, tenant isolation semantics, and idempotent demo seed usability.

## Scope

### In scope

- Backend password authentication with adaptive hashing (bcrypt).
- Org-bound JWT access tokens and opaque rotating refresh tokens with server-side session storage, `sid` linkage, membership revalidation on refresh, and family-scoped theft detection.
- Auth endpoints under `/api/v1`:
  - `POST /api/v1/auth/login`
  - `POST /api/v1/auth/refresh`
  - `POST /api/v1/auth/logout`
  - `POST /api/v1/auth/select-organization`
  - `POST /api/v1/auth/accept-invitation`
  - `GET /api/v1/me`
- Organization administration APIs (tenant-scoped, RBAC-protected):
  - `GET /api/v1/organizations/current`
  - `PATCH /api/v1/organizations/current`
  - `GET /api/v1/organizations/current/members`
  - `POST /api/v1/organizations/current/members` (existing-user membership attach only)
  - `POST /api/v1/organizations/current/invitations`
  - `PATCH /api/v1/organizations/current/members/{membership_id}`
- Unified `RequestContext` (including `session_id`) replacing dev-only resolution on all protected routes.
- RBAC permission matrix and FastAPI dependencies (`require_permission`, role helpers).
- Strict auth audit transaction semantics (success audits roll back with failed mutations).
- Atomic Postgres-backed rate-limit baseline with trusted-proxy rules, lazy bounded cleanup, and test reset.
- Alembic migration `002` for auth session, audit, invitation, rate-limit tables, and membership composite consistency constraints.
- Seed CLI: bcrypt demo passwords for known demo identities only; `--print-context` JSON for deterministic verification.
- Backward-compatible dev auth (`DEV_AUTH_ENABLED=true`) for curl/tests only.
- Next.js login/session shell with session-presence cookie UX, authenticated-layout bootstrap refresh, protected navigation, org admin placeholder pages.
- Flutter login/session shell with tracked Android/iOS scaffolding, secure credential storage, typed API client, refresh single-flight, logout/expiry behavior.
- Automated backend, web, and mobile tests covering auth, RBAC, CSRF, route gating, sid/select-org isolation, refresh concurrency, and insecure persistence/logging guards.

### Out of scope

- Reference-data CRUD/sync APIs and web catalog screens (**Phase 03**).
- Mobile bootstrap, catalog watermark sync, and SQLite local database (**Phase 03/04**).
- Pickup mobile workflow, offline sync queue, and draft/submit UX (**Phase 04**).
- Evidence uploads, attachment authorization, and MinIO private object lifecycle (**Phase 05**).
- Operations pickup queue, event stack UI, acknowledge/reject commands (**Phase 06**).
- Outbox worker, adapter registry, mock/Trimble delivery (**Phase 07**).
- Full observability hardening, cluster-wide rate limits, secret encryption at rest, security headers review (**Phase 08**).
- External identity provider (OAuth/SAML), MFA, password-reset email delivery, CAPTCHA.
- Driver profile CRUD beyond membership linkage (**Phase 03**).
- Destructive deletion of users, memberships, or audit records.
- Removing obsolete AI chat/content UI entirely (**Phase 09**); Phase 02 adds parallel auth shell and stops routing users into chat as default landing.
- Real Trimble integration, worker processing, attachment flows.
- Returning temporary passwords or invitation tokens in API responses outside explicit dev-only disclosure flag.
- Server-side access-token revocation lists (access JWT valid until `exp` after logout).

## Current-State Findings

Grounded inspection of the accepted Phase 01 worktree on `main`:

| Area | Current state | Relevant symbols/paths |
|------|---------------|------------------------|
| Auth dependency | Dev-only bearer token resolver; no password/JWT/session | `backend/app/core/dev_auth.py` — `resolve_dev_context()`, `RequestContext`; `backend/app/core/dependencies.py` — `get_request_context()` |
| Protected routes | All pickup routes depend on dev auth | `backend/app/api/v1/pickup_requests.py` — `Depends(get_request_context)` on all handlers |
| Identity models | Users have `password_hash` column but seed writes placeholder `"dev"` | `backend/app/models/identity.py` — `User.password_hash`, `OrganizationMembership.role`, `OrganizationMembership.is_active` |
| Membership constraints | Composite `(id, organization_id)` exists; no `(id, organization_id, user_id)` unique key yet | `backend/alembic/versions/001_initial_pickup_schema.py` — `uq_org_memberships_id_org` |
| Roles enum | Four MVP roles defined | `backend/app/core/enums.py` — `MembershipRole`, `ActorType` |
| Seed CLI | Idempotent org/user/membership upsert; no real passwords | `backend/app/cli/seed.py` — `_upsert_user(..., password_hash="dev")` |
| Config | Dev auth flags only | `backend/app/config.py` — `dev_auth_enabled`, `dev_auth_token_prefix` |
| Error envelope | Stable machine-readable errors with correlation ID | `backend/app/core/errors.py`, `backend/app/schemas/errors.py`, `backend/app/core/middleware.py` |
| Migrations | Single migration `001_initial_pickup_schema` | no auth session tables |
| Tests | Use dev auth headers via fixture | `backend/tests/conftest.py` — `auth_headers()`, `DEV_AUTH_ENABLED=true` |
| Frontend | Obsolete AI chat shell; no auth | `frontend/src/app/page.tsx`, `Chat.tsx` |
| Mobile | No auth; **no tracked platform folders** | `mobile/lib/main.dart`, `config.dart`; no `android/`, `ios/` |
| Pickup tests | Dynamic payload builder | `backend/tests/conftest.py` — `pickup_payload()` |

### Repository risks relevant to Phase 02

1. Placeholder passwords on seeded users (`password_hash="dev"`).
2. Single dev-only auth path in `get_request_context()`.
3. Refresh cookie Path=`/api/v1/auth` invisible to Next.js middleware on app routes.
4. No device-scoped session binding for org switch without `sid` + refresh credential pairing.
5. Concurrent refresh requires coherent already-rotated policy (not access-only replay of unstored plaintext).
6. Pickup idempotency must not regress during auth refactor.

## Architecture

### Target auth module layout

```text
backend/
  alembic/versions/002_auth_sessions_and_audit.py
  app/
    core/
      auth_context.py          # RequestContext + session_id
      auth_resolver.py
      permissions.py
      rate_limit.py            # atomic Postgres buckets
      security.py              # cookie flags, CSRF (web only)
      dev_auth.py
      dependencies.py
    models/auth.py
    services/password.py, tokens.py, auth_service.py, membership_admin.py, auth_audit.py
    api/v1/auth.py, organizations.py, me.py

frontend/
  src/middleware.ts            # pickup_session presence only
  src/lib/auth/session.tsx     # bootstrap refresh + single-flight mutex
  src/app/(authenticated)/layout.tsx

mobile/
  android/, ios/               # flutter create --platforms=android,ios .
  lib/services/api_client.dart, secure_session_store.dart
  lib/providers/auth_provider.dart
```

### Session identity: `sid` in access JWT and RequestContext

Every access JWT includes **`sid`** = `auth_refresh_sessions.id` for the issuing device session.

```python
@dataclass
class RequestContext:
    user_id: UUID
    organization_id: UUID
    role: str
    actor_type: str
    session_id: UUID          # refresh session id (sid claim); traceability + select-org binding
    correlation_id: UUID
```

Access JWT required claims: `sub`, `org_id`, `role`, `sid`, `jti`, `iat`, `exp`, `iss`, `aud`, `typ`.

**`sid` purpose (explicit):**

- Device-bound **select-organization** binding (must match refresh credential session row).
- Traceability/audit correlation for auth events.
- **Not** used to reject normal protected API calls when the refresh row is later revoked.

**Role snapshot rule:** before every access JWT issuance (login, refresh, select-organization), reload active membership for `(user_id, organization_id)` and set JWT `role` from membership row, updating `auth_refresh_sessions.role` in the same transaction.

### Org-bound refresh session model

```text
POST /auth/login
  verify password → resolve org → create auth_refresh_sessions row (sid)
  issue access JWT { sub, org_id, role, sid }
  web: set cookies; mobile: return refresh_token body

POST /auth/refresh
  resolve refresh credential (cookie XOR body)
  SELECT session FOR UPDATE by token_hash
  revalidate user + membership; refresh role snapshot from membership
  rotate refresh (Case A) OR already-rotated grace response (Case B)

POST /auth/select-organization
  requires BOTH:
    (1) valid access JWT with sid claim
    (2) same-device refresh credential (web cookie | mobile body) for an ACTIVE session row
  locate session FOR UPDATE by refresh token_hash
  assert session.id == access JWT sid AND session.user_id == access JWT sub
  verify target membership active for sub
  UPDATE session organization_id, membership_id, role
  issue new access JWT with same sid, new org_id/role
```

This prevents device A's stolen access JWT from repointing device B's refresh session: without B's refresh credential, select-organization cannot locate/update B's session row.

### `POST /auth/select-organization` — exact device session binding

| Transport | Required inputs | Session lookup | Lock |
|-----------|-----------------|----------------|------|
| Web | `Authorization: Bearer <access_jwt>`; HttpOnly `refresh_token` cookie; `X-CSRF-Token`; `X-Client-Platform: web` | hash(refresh cookie) → row | `SELECT ... FOR UPDATE` |
| Mobile | `Authorization: Bearer <access_jwt>`; JSON `{ "refresh_token": "..." }`; `X-Client-Platform: mobile` | hash(body token) → row | `SELECT ... FOR UPDATE` |

Validation sequence (single DB transaction):

1. Resolve refresh credential; reject ambiguous/missing sources (`422`/`401`).
2. Load session row `FOR UPDATE` by `token_hash`; must be **active** (not revoked, not expired).
3. Decode access JWT; require `sid == session.id` and `sub == session.user_id`.
4. Web only: validate CSRF against `session.csrf_token_hash` (must be non-null).
5. Validate target `organization_id` is an active membership for `sub`.
6. Update session org binding; refresh role from membership; audit `auth.organization.selected`.
7. Issue new access JWT; commit.

Errors:

- `sid` mismatch → `401 auth.session_mismatch`.
- Missing refresh credential → `401 auth.refresh_required`.
- Revoked/expired refresh session → `401 auth.refresh_invalid` / `auth.session_revoked`.
- CSRF failure (web) → `403 auth.csrf_invalid`.

### Normal JWT resolver vs refresh-session revocation

**Normal protected routes** (`GET /me`, pickup APIs, org admin, etc.) validate:

1. JWT signature, pinned `iss`/`aud`/`typ`, required claims including `sid` present and well-formed UUID.
2. Token not expired (30s skew).
3. User `sub` exists and `is_active`.
4. Active membership for `(sub, org_id claim)`; `role` claim matches membership role.

The resolver **does not** query `auth_refresh_sessions.revoked_at` for normal requests. Therefore:

- After logout, an already-issued access JWT continues to authorize API calls until natural `exp` (default 15m).
- Refresh and select-organization remain blocked once the refresh session is revoked.
- Threat acceptance: stolen access JWT window bounded by short TTL; logout immediately stops renewal.

**Tests required:**

- Logout revokes refresh; subsequent refresh → `401`.
- Access JWT issued before logout still works on `GET /me` until exp (or test with frozen clock).
- Select-organization with revoked refresh credential → `401` even if access JWT still valid.

### Authentication model (access + refresh)

```text
Access JWT (15m default): Bearer Authorization header; memory-only on clients
Refresh token (7d default): opaque; hashed at rest; bound to org + membership + sid
Web session-presence cookie pickup_session=1: Path=/; presence UX only; no identity; HttpOnly
```

### Cookie versus Bearer decisions

| Client | Access token | Refresh token | Session presence | API Authorization |
|--------|--------------|---------------|------------------|-------------------|
| Next.js web | In-memory React state only | HttpOnly `refresh_token`, Path=`/api/v1/auth` | HttpOnly `pickup_session=1`, Path=`/` | `Authorization: Bearer <access_jwt>` |
| Flutter mobile | In-memory `AuthProvider` | `flutter_secure_storage` | Navigator gate (no cookie) | `Authorization: Bearer <access_jwt>` |
| curl/tests (dev) | N/A | N/A | N/A | `Bearer dev:<email>` when `DEV_AUTH_ENABLED=true` |

### Exact cookie flags and clearing parity

Cookie names and set attributes (via centralized `security.set_auth_cookies()` / `clear_auth_cookies()`):

| Cookie | HttpOnly | Secure | SameSite | Path | Domain | Value |
|--------|----------|--------|----------|------|--------|-------|
| `refresh_token` | **true** | `true` when `APP_ENVIRONMENT != development` else `false` | **Lax** | `/api/v1/auth` | `AUTH_COOKIE_DOMAIN` if set, else host-only | opaque refresh |
| `pickup_session` | **true** | same as above | **Lax** | `/` | same | literal `1` (no identity) |
| `csrf_token` | **false** | same as above | **Lax** | `/` | same | CSRF plain (web sessions only) |

**Clearing (backend only for HttpOnly cookies):**

- `clear_auth_cookies(response)` sets **all three** cookies with identical `Path`/`Domain`/`SameSite`/`Secure` as set time, `Max-Age=0`.
- Used on: logout success, refresh failure (`401`/`403`/`422`), and other non-`409` auth failures on web refresh path.
- **Exception:** `409 auth.refresh_already_rotated` MUST NOT emit clearing `Set-Cookie` headers.
- **Frontend/JavaScript cannot clear HttpOnly cookies** (`refresh_token`, `pickup_session`). Client code clears **in-memory access token state only** and redirects to `/login`.
- Readable `csrf_token` may be overwritten/cleared by backend response headers; frontend must not assume document.cookie manipulation clears HttpOnly cookies.

If bootstrap refresh fails due to **network/unreachable backend**, frontend shows error/login UI and clears memory state only; middleware may still see stale `pickup_session` until a successful backend response clears it — bootstrap `/me` failure after unreachable refresh is acceptable UX debt; user re-login forces new cookie set.

### `pickup_session` semantics

- Contains **no user/org/session identity**; value is constant `1`.
- Purpose: allow Next.js middleware to skip protected routes when obviously logged out.
- Set by backend on successful login and successful refresh.
- Cleared by backend `Set-Cookie Max-Age=0` on logout and non-`409` refresh failure responses.
- Middleware treats absence as unauthenticated redirect; presence does **not** prove valid session — authenticated layout bootstrap refresh is authoritative.

### Refresh source mutual exclusivity

| Client | `X-Client-Platform` | Refresh source | Body `refresh_token` | Cookie `refresh_token` |
|--------|---------------------|----------------|----------------------|------------------------|
| Web | `web` | cookie | MUST be absent | REQUIRED |
| Mobile | `mobile` | body | REQUIRED | MUST be absent |

- Both present → `422 auth.refresh_source_ambiguous`
- Neither → `401 auth.refresh_invalid`
- Platform/header mismatch → `422 auth.client_platform_mismatch`

Applies to `POST /auth/refresh`, `POST /auth/logout`, and `POST /auth/select-organization`.

### CSRF strategy (web cookie sessions only)

- `auth_refresh_sessions.csrf_token_hash` is **NULL** for mobile-created sessions.
- Web login/refresh generates CSRF plain + hash stored on session row.
- `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/select-organization` (web) require `X-CSRF-Token` matching session CSRF hash.
- Mobile endpoints skip CSRF entirely.
- On refresh rotation, rotate CSRF with successor web session.

### Refresh rotation, concurrency, and reuse policy

Implemented in `tokens.rotate_refresh_session()`:

```python
async with session.begin():
    row = await session.execute(
        select(RefreshSession)
        .where(RefreshSession.token_hash == presented_hash)
        .with_for_update()
    )
    s = row.scalar_one_or_none()

    # Case A: active session — rotate once
    if s and s.revoked_at is None and not expired:
        successor = create_successor(s)
        s.revoked_at = now(); s.replaced_by_id = successor.id
        refresh_role_from_membership(successor)
        return issue_full_rotation(successor)

    # Case B: already rotated within grace — stable error, NO family revoke, NO Set-Cookie clear
    if s and s.revoked_at and s.replaced_by_id and within_grace(s.revoked_at):
        raise AppError(
            code="auth.refresh_already_rotated",
            message="Refresh token was already rotated.",
            http_status=409,
            details={"retry_after_ms": 500},
        )

    # Case C: reuse after grace — theft suspicion
    if s and s.revoked_at:
        revoke_family(s.family_id)
        audit auth.refresh.reuse_detected
        raise AppError(code="auth.session_revoked", http_status=401)

    raise AppError(code="auth.refresh_invalid", http_status=401)
```

**Client behavior (mandatory):**

- Module-level refresh **single-flight mutex** (web `session.tsx`, mobile `AuthProvider`). Legitimate same-client concurrent refresh should not occur under normal operation.
- Grace `409` path protects **multi-tab / race** scenarios and prevents false family revocation.

**Web `409 auth.refresh_already_rotated` retry:**

- Wait `retry_after_ms`, retry refresh **once**.
- Retry can succeed **only if** the browser cookie jar already received the winner's `Set-Cookie` refresh update (e.g. parallel tab or earlier response applied). Same-tab single-flight typically avoids needing this path.
- Do not clear cookies on `409`; response has no clearing headers.

**Mobile `409` / lost rotation response:**

- Mobile has **no shared cookie jar**. If Case A rotation committed server-side but the client never persisted the successor `refresh_token` to secure storage, the old token returns `409` within grace, then still cannot yield successor plaintext.
- **Recovery is impossible without re-login.** Mobile client: on `409`, retry once; if still failing or still holding stale token, clear secure storage and navigate to login.
- Do **not** document or test mobile `409` retry as guaranteed success.

**Removed:** grace access-only response; network-loss test assuming recovery without successor token possession.

### Deterministic auth resolver precedence

1. Missing/malformed `Authorization` → `401 auth.credentials_invalid`.
2. **Dev path first:** if `DEV_AUTH_ENABLED` and token starts with `{dev_auth_token_prefix}:` → `resolve_dev_context()` (Phase 01).
3. **JWT path:** pinned HS256; `iss`, `aud`, `typ=access`; required claims including `sid`; 30s skew; validate user active + membership active for `(sub, org_id)`; verify `role` claim matches membership.
4. Build `RequestContext` including `session_id=sid`.

Production startup fails if `APP_ENVIRONMENT=production` and `JWT_SECRET` missing or < 32 bytes entropy.

### Next.js protection and bootstrap

1. **Middleware:** protected paths require `pickup_session` cookie; else redirect `/login`. No backend call; no identity inferred.
2. **Authenticated layout:** on mount, single-flight `POST /auth/refresh` with credentials + CSRF. Success → memory access token + `/me`. On auth failure (non-`409`): clear **memory state only**, redirect `/login`; rely on backend response `Set-Cookie` clears for HttpOnly cookies. On unreachable backend: show error/login; do not claim cookies were cleared client-side.

Root `/` redirects to `/dashboard` or `/login`.

## Data Contracts

### Migration `002_auth_sessions_and_audit`

Revision `002`, depends on `001`. Creates new tables; adds membership consistency constraint to existing table.

#### Membership composite consistency (added in 002)

```sql
ALTER TABLE organization_memberships
  ADD CONSTRAINT uq_org_memberships_id_org_user
  UNIQUE (id, organization_id, user_id);
```

#### `auth_refresh_sessions`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID | PK; **sid** |
| `user_id` | UUID | FK → users.id NOT NULL |
| `organization_id` | UUID | FK → organizations.id NOT NULL |
| `membership_id` | UUID | NOT NULL |
| `role` | VARCHAR(64) | snapshot; refreshed from membership before access issue |
| `family_id` | UUID | NOT NULL |
| `client_platform` | VARCHAR(16) | `web` or `mobile` NOT NULL |
| `token_hash` | VARCHAR(64) | NOT NULL UNIQUE |
| `csrf_token_hash` | VARCHAR(64) | **NULL allowed**; required when `client_platform='web'` |
| `expires_at` | TIMESTAMPTZ | NOT NULL |
| `revoked_at` | TIMESTAMPTZ | NULL |
| `replaced_by_id` | UUID | NULL FK → auth_refresh_sessions.id |
| `created_at` / `updated_at` / `last_used_at` | TIMESTAMPTZ | |
| `ip_hash` | VARCHAR(64) | NULL |
| `user_agent` | VARCHAR(512) | NULL |

Constraints:

```sql
CONSTRAINT fk_auth_refresh_sessions_membership_org_user
  FOREIGN KEY (membership_id, organization_id, user_id)
  REFERENCES organization_memberships(id, organization_id, user_id)

CONSTRAINT fk_auth_refresh_sessions_membership_org
  FOREIGN KEY (membership_id, organization_id)
  REFERENCES organization_memberships(id, organization_id)

CONSTRAINT chk_auth_refresh_sessions_web_csrf
  CHECK (client_platform <> 'web' OR csrf_token_hash IS NOT NULL)

CREATE INDEX ix_auth_refresh_sessions_user_org_active
  ON auth_refresh_sessions (user_id, organization_id, revoked_at, expires_at)
CREATE INDEX ix_auth_refresh_sessions_family_id
  ON auth_refresh_sessions (family_id)
```

#### `auth_audit_events`, `organization_invitations`, `auth_rate_limit_buckets`

```sql
CREATE INDEX ix_auth_audit_events_org_created ON auth_audit_events (organization_id, created_at DESC)
CREATE INDEX ix_auth_audit_events_type_created ON auth_audit_events (event_type, created_at DESC)
CREATE UNIQUE INDEX uq_organization_invitations_open_email ON organization_invitations (organization_id, email) WHERE accepted_at IS NULL AND revoked_at IS NULL
CREATE INDEX ix_auth_rate_limit_buckets_updated_at ON auth_rate_limit_buckets (updated_at)
```

### Access JWT contract (pinned)

```json
{
  "sub": "<user_uuid>",
  "org_id": "<organization_uuid>",
  "role": "driver",
  "sid": "<refresh_session_uuid>",
  "jti": "<uuid>",
  "iat": 1710000000,
  "exp": 1710000900,
  "iss": "pickup-platform",
  "aud": "pickup-api",
  "typ": "access"
}
```

### Demo password hash upgrade (development only)

Runs only when `DEMO_PASSWORD_UPGRADE_ENABLED=true` **and** email ∈ `SEEDED_DEMO_USER_EMAILS` allowlist in `seed.py`. Never upgrades arbitrary production users.

## API Contracts

### `POST /api/v1/auth/login`

Headers: `X-Client-Platform: web|mobile` (required).

Web sets all three cookies per exact flags above. Mobile returns `refresh_token` in JSON body only.

### `POST /api/v1/auth/refresh`

Web: cookie only + CSRF. Mobile: body only, no CSRF.

Success `200`: access token + rotated refresh (cookie or body).

Failure responses (web, except `409 already_rotated`): include `clear_auth_cookies()` headers.

Grace loser: `409 auth.refresh_already_rotated` — **no** clearing `Set-Cookie` headers.

### `POST /api/v1/auth/logout`

Requires refresh credential + platform rules; web requires CSRF. Revokes session; clears all auth cookies via backend headers. Idempotent `204`.

Logout does **not** revoke outstanding access JWT before `exp` (documented).

### `POST /api/v1/auth/select-organization`

Requires access JWT **and** active refresh credential; validates `sid` binding as specified above.

### RBAC and onboarding

Unchanged matrix. `pickup.submit` driver-only (MASTER_PLAN §6.1, §9). Invitation-only onboarding for new emails; no temporary passwords; dev token disclosure only when `INVITATION_TOKEN_DISCLOSURE_ENABLED=true`.

### Auth audit durability semantics (exact)

| Event | Transaction rule |
|-------|------------------|
| `auth.login.failure` | **Only** best-effort separate transaction; failure to audit must not block login response |
| `auth.login.success` | Same transaction as session insert; **rollback login if audit insert fails** |
| `auth.refresh.success` | Same transaction as rotation; rollback rotation if audit fails |
| `auth.refresh.reuse_detected` | Same transaction as family revocation |
| `auth.logout` | Same transaction as session revoke |
| `auth.organization.selected` | Same transaction as session org update |
| `membership.*`, `invitation.*` success events | Same transaction as mutation; **any audit failure rolls back mutation** |
| Failed admin mutations | No success audit row persisted |

### Rate-limit baseline (atomic cross-process)

Fixed-window algorithm. Server computes:

```python
window_start = floor_utc(now, window_seconds)  # UTC bucket floor aligned to epoch
```

Single atomic upsert; decision uses `RETURNING` only:

```sql
INSERT INTO auth_rate_limit_buckets (bucket_key, window_start, request_count, updated_at)
VALUES (:bucket_key, :window_start, 1, now())
ON CONFLICT (bucket_key) DO UPDATE
  SET request_count = CASE
        WHEN auth_rate_limit_buckets.window_start < EXCLUDED.window_start THEN 1
        ELSE auth_rate_limit_buckets.request_count + 1
      END,
      window_start = GREATEST(auth_rate_limit_buckets.window_start, EXCLUDED.window_start),
      updated_at = now()
RETURNING request_count, window_start;
```

- If `request_count > limit` after upsert → `429 auth.rate_limited` with `Retry-After = window_start + window_seconds - now()`.
- Window rollover resets count via `EXCLUDED.window_start` comparison (new floor > stored floor).
- Lazy cleanup: probabilistic delete on increment + lifespan sweep every 30 minutes for `updated_at < now() - interval '2 hours'`.
- Tests: `AUTH_RATE_LIMIT_ENABLED=false` default in conftest; dedicated tests use frozen clock.

## Ordered Implementation Steps

Steps 1–14 unchanged in intent; key file notes:

- **Step 2:** membership composite FK; nullable CSRF with CHECK.
- **Step 4:** sid in JWT; resolver does not check refresh revocation on normal routes.
- **Step 5:** select-org requires active refresh; refresh failure emits cookie clears (except 409).
- **Step 7:** atomic upsert rate limit with UTC window floor.
- **Step 11:** frontend memory-only clear; no HttpOnly cookie deletion claims.
- **Step 13:** tests for post-logout access JWT still valid; cookie clear response headers; mobile 409 → re-login.

## Migrations, Compatibility, Rollout, Rollback

Rollout/compat/rollback unchanged: `002` additive; dev auth preserved; downgrade `001` drops auth tables.

## Tests

### Backend (required cases)

| Module | Cases |
|--------|-------|
| `test_auth_refresh.py` | Case A rotate; Case B grace → `409` without family revoke and **without** `Set-Cookie` clear headers; post-grace → family revoke |
| `test_auth_refresh_cookies.py` | refresh `401`/`403` responses include clearing headers for all three cookies with Path/Domain parity; `409` does not |
| `test_auth_logout_access_window.py` | access JWT works on protected route after logout until exp; refresh denied after logout |
| `test_auth_select_organization.py` | valid sid+credential updates org; sid mismatch → `401`; revoked refresh blocks select-org even with valid access JWT |
| `test_auth_refresh_grace_web.py` | two parallel refresh with same old cookie: one `200`, one `409`; no family revoke |
| `test_auth_refresh_grace_mobile.py` | rotation committed, client holds old token → `409`; retry still cannot recover without successor in storage → re-login required |
| `test_auth_session_role_refresh.py` | membership role change reflected on next access issuance |
| `test_rate_limit.py` | concurrent increments across connections; UTC window floor rollover; lazy cleanup |
| `test_membership_admin_rollback.py` | audit failure rolls back mutation |
| `test_auth_audit.py` | login failure audit best-effort separate txn |
| `test_pickup_submit_rbac.py` | driver 201; admin 403 |

### Web (required)

| Test | Cases |
|------|-------|
| `session.test.ts` | bootstrap refresh; auth failure clears memory state only (mock: no document.cookie HttpOnly manipulation) |
| `middleware.test.ts` | no `pickup_session` → redirect |
| `csrf.test.ts` | refresh/select-org include CSRF header |
| `session.test.ts` | `409 already_rotated` single retry; no memory clear on 409 |

### Mobile (required)

| Test | Cases |
|------|-------|
| `auth_provider_test.dart` | secure storage; concurrent 401 single-flight |
| `api_client_refresh_test.dart` | `409` then failed retry clears storage and routes to login |
| `select_organization_test.dart` | sends refresh body + access JWT |

## Verification Commands

```bash
# Backend
cd backend
python -m pip install -e ".[dev]"
export POSTGRES_HOST=localhost POSTGRES_PORT=5432 POSTGRES_USER=agent POSTGRES_PASSWORD=devpassword
export JWT_SECRET=$(openssl rand -hex 32)
export DEV_AUTH_ENABLED=true AUTH_RATE_LIMIT_ENABLED=false DEMO_PASSWORD_UPGRADE_ENABLED=true
ruff check app tests && pytest -q

# Docker stack
cd ..
make up && make migrate && make seed-all-demos && make verify

# Deterministic demo context
CTX=$(docker compose run --rm backend python -m app.cli.seed --print-context demo-logistics)
ORG_ID=$(echo "$CTX" | jq -r .organization_id)
DRIVER_PROFILE_ID=$(echo "$CTX" | jq -r .driver_profile_id)
WAREHOUSE_ID=$(echo "$CTX" | jq -r .warehouse_id)
PROJECT_ID=$(echo "$CTX" | jq -r .project_id)
ITEM_ID=$(echo "$CTX" | jq -r .item_id)

# Login (mobile platform header → refresh in response body)
ACCESS=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -H "X-Client-Platform: mobile" \
  -d '{"email":"driver@demo.local","password":"DemoPass123!"}' | jq -r .access_token)

# Pickup submit — shell-generated UUIDs; client_request_id == Idempotency-Key
CLIENT_REQUEST_ID=$(uuidgen | tr '[:upper:]' '[:lower:]')
CLIENT_LINE_ID=$(uuidgen | tr '[:upper:]' '[:lower:]')
OCCURRED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
curl -s -X POST http://localhost:8000/api/v1/pickup-requests \
  -H "Authorization: Bearer $ACCESS" \
  -H "Idempotency-Key: $CLIENT_REQUEST_ID" \
  -H "Content-Type: application/json" \
  -d "$(jq -n \
    --arg cid "$CLIENT_REQUEST_ID" \
    --arg line "$CLIENT_LINE_ID" \
    --arg driver "$DRIVER_PROFILE_ID" \
    --arg wh "$WAREHOUSE_ID" \
    --arg proj "$PROJECT_ID" \
    --arg item "$ITEM_ID" \
    --arg occurred "$OCCURRED_AT" \
    '{
      client_request_id: $cid,
      driver_profile_id: $driver,
      warehouse_id: $wh,
      project_id: $proj,
      notes: "Phase 02 JWT submit",
      occurred_at: $occurred,
      offline_created: false,
      items: [{ client_line_id: $line, item_id: $item, quantity: "1", unit: "ea" }]
    }')" | jq .

# Dev auth regression — one DEV_CLIENT_REQUEST_ID for body and header
DEV_CLIENT_REQUEST_ID=$(uuidgen | tr '[:upper:]' '[:lower:]')
DEV_CLIENT_LINE_ID=$(uuidgen | tr '[:upper:]' '[:lower:]')
DEV_OCCURRED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
curl -s -X POST http://localhost:8000/api/v1/pickup-requests \
  -H "Authorization: Bearer dev:driver@demo.local" \
  -H "X-Organization-Id: $ORG_ID" \
  -H "Idempotency-Key: $DEV_CLIENT_REQUEST_ID" \
  -H "Content-Type: application/json" \
  -d "$(jq -n \
    --arg cid "$DEV_CLIENT_REQUEST_ID" \
    --arg line "$DEV_CLIENT_LINE_ID" \
    --arg driver "$DRIVER_PROFILE_ID" \
    --arg wh "$WAREHOUSE_ID" \
    --arg proj "$PROJECT_ID" \
    --arg item "$ITEM_ID" \
    --arg occurred "$DEV_OCCURRED_AT" \
    '{
      client_request_id: $cid,
      driver_profile_id: $driver,
      warehouse_id: $wh,
      project_id: $proj,
      notes: "dev auth",
      occurred_at: $occurred,
      offline_created: false,
      items: [{ client_line_id: $line, item_id: $item, quantity: "1", unit: "ea" }]
    }')" | jq .

# Frontend
cd frontend && npm install && npm run typecheck && npm run test:unit

# Mobile
cd mobile && flutter pub get && flutter analyze && flutter test
```

## Acceptance Criteria

Phase 02 is accepted when all are true:

1. `alembic upgrade head` applies `002` including `uq_org_memberships_id_org_user` and session composite FK.
2. Allowlisted demo users authenticate with `DemoPass123!`; non-allowlisted users never auto-rewritten.
3. Access JWT and `RequestContext` include `sid`; select-organization requires active refresh credential + matching `sid`; cross-device org switch denied.
4. Normal JWT resolver accepts valid access JWT after logout until `exp`; refresh denied after logout.
5. Refresh rotation uses `SELECT FOR UPDATE`; grace loser gets `409` without family revoke and without clearing cookie headers; post-grace reuse revokes family.
6. Role snapshot refreshed from membership before every access issuance.
7. Web refresh failure and logout return backend `Set-Cookie` clears for all auth cookies; frontend clears memory state only.
8. Cookie vs body refresh mutually exclusive; duplicate sources → `422`.
9. Web CSRF required; mobile sessions have `csrf_token_hash IS NULL`.
10. Cookie set/clear uses exact Secure/HttpOnly/SameSite/Path/Domain parity.
11. `pickup_session` is presence-only; backend clears it on logout and non-`409` refresh failure.
12. Resolver: dev prefix before JWT with pinned claims; production secret validation.
13. Org admin + invitation flows work; no temporary passwords.
14. Audit: login failure best-effort separate txn; success audits roll back with failed mutations.
15. Rate limits use atomic upsert with UTC window floor; lazy cleanup; `Retry-After` tested.
16. `pickup.submit` driver-only; Phase 01 idempotency/tenant tests pass under JWT and dev auth.
17. Automated web/mobile tests pass; mobile `409` recovery not assumed; cookie clear header tests pass.
18. Mobile Android/iOS scaffolding committed; secure storage used.
19. `DEV_AUTH_ENABLED=false` disables dev bearer path.
20. `ruff`, `pytest`, frontend typecheck + unit tests, `flutter analyze` + tests all pass.

## Risks and Edge Cases

| Risk | Mitigation |
|------|------------|
| Cross-device org hijack via stolen access JWT | select-organization requires active refresh credential + sid match |
| Access JWT usable after logout | Accepted short window; refresh revoked immediately; documented |
| Loser stuck after concurrent refresh (web) | `409` + cookie jar may already have winner token; single-flight minimizes races |
| Lost mobile rotation response | No successor plaintext recovery; re-login required |
| Stale `pickup_session` after network failure | Bootstrap shows login/error; backend clear on next successful auth response |
| JS cannot clear HttpOnly cookies | Backend emits clearing headers; frontend clears memory only |
| False family revocation | Grace window before theft revocation |
| Rate limit race | Single Postgres upsert RETURNING decision |
| curl Idempotency mismatch | shell UUID variables shared between header and body |

## Stable Todo Index

| ID | Summary |
|----|---------|
| `phase02-01-auth-config` | JWT/password/cookie/CSRF/rate-limit + production validation |
| `phase02-02-migration-auth` | Alembic 002 sessions + membership composite FK + audits + buckets |
| `phase02-03-password-security` | bcrypt + allowlisted demo hash upgrade flag |
| `phase02-04-token-service` | sid JWT + FOR UPDATE rotation + already-rotated grace policy |
| `phase02-05-auth-context-rbac` | deterministic resolver + permission matrix |
| `phase02-06-auth-api` | login/refresh/logout/me/select-org + sid/cookie/body contracts |
| `phase02-07-org-admin-api` | org profile + secure membership/invitation admin |
| `phase02-08-auth-audit-rate-limit` | strict audit txn semantics + atomic Postgres rate limits |
| `phase02-09-seed-migration` | demo passwords + `--print-context` + allowlisted upgrade |
| `phase02-10-pickup-auth-compat` | unified auth + pickup.submit driver-only |
| `phase02-11-web-auth-shell` | presence cookie UX + bootstrap refresh + protected nav |
| `phase02-12-mobile-auth-shell` | android/ios scaffolding + secure storage + refresh shell |
| `phase02-13-tests` | backend + web/mobile automated session/sid/CSRF/gating tests |
| `phase02-14-verification` | deterministic curl with Idempotency-Key parity |
