# Subscription System — Design

Tenant: `Organization`. Every business feature (parties, products, sales, transactions, slips) is scoped to an org, so the subscription locks the **organization**, not the individual user. Auth endpoints and the billing endpoints themselves stay reachable so a locked-out owner can still log in, see the paywall state, and buy a package.

---

## 1. Requirements

1. **28-day free trial**, counted from the moment of registration (user + organization creation). The trial length is **changeable from Django admin**.
2. **Hard lock after trial expiry**: the organization cannot use any feature (read *and* write) until a package is purchased.
3. **Buying a package unlocks** all features for the plan's period.
4. Trial expiry detection and subscription lifecycle transitions run as **Celery background tasks**.

## 2. Existing hooks the design builds on

| Already in the codebase | Where |
|---|---|
| `HasActiveSubscription` permission class (expects `org.subscription` with statuses `trialing / active / past_due / cancelled / expired`) | `apps/core/permissions.py` |
| `SubscriptionBlockedError` (HTTP 402, code `subscription_required`) and `PlanLimitExceededError` | `apps/core/exceptions.py` |
| `SUBSCRIPTION_GRACE_PERIOD_DAYS` env setting | `fish_record/settings/base.py` |
| Celery app, Redis broker, `django_celery_beat` (DatabaseScheduler), `django_celery_results` | `fish_record/celery.py`, settings |
| Billing app stub + URL mount at `/api/v1/billing/` | `apps/billing/*`, `fish_record/urls.py` |
| Documented endpoint contracts (plans, subscription, checkout, SSLCommerz webhook) | `docs/API_ENDPOINTS.md` §9–§10 |

## 3. Data model (`apps/billing/models.py`)

All models inherit `apps.core.models.TimeStampedModel`, use Bangla verbose names, and follow the existing FK-to-`tenants.Organization` pattern.

### 3.1 `SystemSetting` (singleton)

Global, admin-editable knobs — one row, enforced via `save()`/admin.

| Field | Type | Default | Purpose |
|---|---|---|---|
| `trial_days` | `PositiveIntegerField` | 28 | Trial length applied to **new** registrations. Changing it does not retroactively move already-running trials; admins extend those per-org with an admin action. |
| `trial_enabled` | `BooleanField` | True | Kill switch: if False, new orgs start `expired` (fully locked) until they pay. |

### 3.2 `Plan`

| Field | Type | Notes |
|---|---|---|
| `code` | Slug, unique | `basic`, `pro` … |
| `name` | CharField | Bangla display name (matches docs: `plan_name`) |
| `price` | Decimal(10,2) | BDT |
| `currency` | CharField(8) | default `BDT` |
| `billing_interval` | Choices `monthly` / `yearly` | Drives `current_period_end` arithmetic |
| `max_users` | PositiveInt | `PlanLimitExceededError` when org user count exceeds |
| `max_sales_per_month` | PositiveInt, nullable | `null` = unlimited (`PlanLimitExceededError` when exceeded) |
| `features` | JSONField (list of strings) | informational for the frontend |
| `is_active` | Boolean | inactive plans hidden from `/billing/plans/` |
| `sort_order` | PositiveInt | listing order |

Managed entirely in Django admin (Jazzmin). Seeded via data migration with the two plans from the docs (`basic` 500/৳, `pro` 1500/৳).

### 3.3 `Subscription`

`OneToOneField(Organization, related_name="subscription")` — the related name the existing permission class already reads.

| Field | Type | Notes |
|---|---|---|
| `organization` | OneToOne → `tenants.Organization` | |
| `plan` | FK → `Plan`, nullable | `null` while trialing |
| `status` | Choices | `trialing`, `active`, `past_due`, `cancelled`, `expired` |
| `trial_ends_at` | DateTimeField, null | Set at registration |
| `current_period_start` / `current_period_end` | DateTimeField, null | Set on activation/renewal |
| `cancel_at_period_end` | Boolean | Owner requested cancellation |
| `cancelled_at` | DateTimeField, null | Audit |
| `trial_extended_count` | PositiveSmallIntegerField | Audit for admin trial extensions |

Properties: `locked` (computed gate, see §5), `days_remaining`, `in_grace`.

### 3.4 `PaymentRecord`

One row per payment attempt/success.

| Field | Type | Notes |
|---|---|---|
| `organization` | FK → Organization | |
| `plan` | FK → Plan | |
| `subscription` | FK → Subscription | convenience |
| `provider` | CharField | `sslcommerz` (extensible to bKash/Nagad later) |
| `amount`, `currency` | Decimal / Char | as charged |
| `session_key` | CharField, indexed | SSLCommerz session |
| `tran_id` | CharField, unique per provider | our generated transaction id |
| `val_id` | CharField, null, indexed | SSLCommerz validation id |
| `status` | Choices | `pending`, `succeeded`, `failed`, `cancelled` |
| `raw_payload` | JSONField | webhook/IPN body, for audit |

### 3.5 `WebhookEvent`

Idempotency ledger for callbacks.

| Field | Type | Notes |
|---|---|---|
| `provider` | CharField | |
| `event_key` | CharField | `tran_id` (or `val_id` when present) |
| `payload` | JSONField | |
| `processed_at` | DateTimeField, null | |
| unique_together | (`provider`, `event_key`) | duplicates answered `200` and ignored |

## 4. Lifecycle — state machine

```
                 register
                    │
                    ▼
               ┌─────────┐   trial_ends_at reached      ┌─────────┐
               │trialing │ ─────────────────────────────▶│ expired │◀─┐
               └─────────┘                               └─────────┘  │
                    │ payment success                        ▲      │
                    ▼                                        │      │
                ┌────────┐  current_period_end without    grace over │
                │ active │ ──────────────────────────▶ ┌─────────┐ │
                └────────┘                              │past_due │─┘
                    ▲   ▲                               └─────────┘
   payment success  │   │ cancel_at_period_end reached
   (re-activation / renewal)                  │
                                                 ▼
                                             cancelled
```

- **`trialing`** — full access. `trial_ends_at = registration_time + trial_days` (from `SystemSetting`). Plan is `null`.
- **`expired`** — trial ended without purchase, or `past_due` grace exhausted, or `cancelled` period ended. Everything except auth + billing endpoints returns **HTTP 402 `subscription_required`** (reads included — the "lock the account" requirement).
- **`active`** — plan purchased. Period = `billing_interval` from `current_period_start`.
- **`past_due`** — paid period ended without a renewal payment. Read/write allowed for `SUBSCRIPTION_GRACE_PERIOD_DAYS` (existing env setting), then Celery flips it to `expired`. *Applies only to lapsed paid subscriptions, never to the trial — the trial locks immediately per the requirement.*
- **`cancelled`** — owner called `POST /billing/subscription/cancel/`; access continues until `current_period_end`, then `expired`.

Purchases from `expired` re-activate the subscription (`expired → active`), which is the unlock path.

## 5. Enforcement (the lock)

### 5.1 Permission class — rework `HasActiveSubscription`

```python
def has_permission(self, request, view):
    # auth + billing views never attach this permission; they are exempt by construction
    org = request.user.membership.organization
    sub = getattr(org, "subscription", None)
    if sub is None:
        raise SubscriptionBlockedError(...)          # 402
    now = timezone.now()
    if sub.status == "trialing" and sub.trial_ends_at and now < sub.trial_ends_at:
        return True
    if sub.status == "active":
        return True
    if sub.status == "past_due" and in-grace(window):
        return True
    if sub.status == "cancelled" and sub.current_period_end and now < sub.current_period_end:
        return True
    raise SubscriptionBlockedError(...)              # 402 for everything else
```

Raising `SubscriptionBlockedError` instead of returning `False` yields the documented **402 `subscription_required`** envelope through the existing custom exception handler (returning `False` would produce a 403, which contradicts the docs). A `past_due` subscription stays fully accessible within grace — hard lock happens at `expired`.

### 5.2 Where it is attached

- Applied to every tenant-scoped viewset in `apps.trading` and the config-mutating views in `apps.tenants` — combined in each viewset's `get_permissions()` alongside the existing role permissions (e.g. `[IsAuthenticated, HasActiveSubscription, IsOwnerOrManager]`).
- **Exempt (never attach):** `/auth/*`, `/organization/` (read-only org info lets the client render the paywall with the org name), `/billing/plans/`, `/billing/subscription/`, `/billing/checkout/`, `/billing/subscription/cancel/`, the SSLCommerz webhook.
- `User.is_active` is **not** touched: a locked owner must still authenticate, list plans, and pay.

### 5.3 Plan limits (secondary gate)

On member-invite/creation and sale creation, compare against the org subscription's plan (`max_users`, `max_sales_per_month`) and raise `PlanLimitExceededError` (402). Trials have no plan → no limits during trial (28 days is the limit itself).

### 5.4 Response metadata

`GET /billing/subscription/` and the login/register payloads include:

```json
"subscription": {
  "status": "trialing",
  "plan": null,
  "plan_name": null,
  "trial_ends_at": "2027-01-13T10:00:00Z",
  "current_period_end": null,
  "locked": false,
  "days_remaining": 28,
  "cancel_at_period_end": false
}
```

`locked: true` is the frontend's single flag for switching the app into paywall mode.

## 6. Registration flow change

In `RegisterSerializer.create()` (atomic block, after `Membership` creation):

```python
trial_days = SystemSetting.load().trial_days if enabled else 0
subscription = Subscription.objects.create(
    organization=organization,
    status=Subscription.Status.TRIALING if trial_days else Subscription.Status.EXPIRED,
    trial_ends_at=timezone.now() + timedelta(days=trial_days),
)
schedule_trial_expiry.send(subscription.id)   # Celery, see §7
```

## 7. Celery tasks (`apps/billing/tasks.py`)

Broker/beat already configured; tasks auto-discovered.

| Task | Trigger | Behaviour (all idempotent — re-running is a no-op) |
|---|---|---|
| `expire_trial(subscription_id)` | `apply_async(eta=subscription.trial_ends_at)` at registration, or by the daily scan | If still `trialing` and `trial_ends_at <= now`: set `status="expired"`. Optionally enqueue a trial-ending notification. |
| `scan_subscriptions()` | **django_celery_beat daily** (e.g. 00:05 Asia/Dhaka) | Reconciliation sweep, the source of truth: flips `trialing → expired`, `past_due → expired` when grace is over, `cancelled → expired` when `current_period_end` passed. ETA tasks are an optimization; the sweep guarantees correctness even if a task or broker restarts. |
| `process_payment_event(webhook_event_id)` | Webhook view / mock-pay view | Runs the gateway's `verify()` (mock: outcome mapping; SSLCommerz later: validation-API call), then mutates state inside `transaction.atomic` (see §8). |
| `send_trial_reminders()` | beat (daily, 09:00) | Logs owners whose trial ends within 3 days; email delivery lands with the notification story. |

Beat schedule registered statically via `CELERY_BEAT_SCHEDULE` (scan at 00:05, reminders at 09:00); django-celery-beat's DatabaseScheduler installs those entries into the database on startup.

## 8. Payment flow (gateway-pluggable — `mock` now, SSLCommerz later)

`BILLING_GATEWAY` selects the implementation behind the `BaseGateway` interface (`apps/billing/gateways.py`). The mock gateway never leaves the machine; SSLCommerz will implement the same two methods (`create_session`, `verify`) without touching any other layer.

1. `POST /api/v1/billing/checkout/ {plan_id}` — owner only. Creates `PaymentRecord(pending)` with a generated `tran_id`, asks the gateway for a session, stores `session_key`, returns `{payment_url, session_key, tran_id, amount, currency, gateway}`. If a subscription is `active`, this endpoint serves as **renewal/upgrade** checkout.
2. With the mock gateway, `payment_url` points at `POST /api/v1/billing/mock-pay/<session_key>/`, which simulates the hosted checkout: body `{"outcome": "success" | "failed" | "cancelled"}` resolves the pending payment and feeds the exact webhook pipeline a real gateway callback would use. With SSLCommerz the same field will carry the hosted-page URL and the IPN/POSTback will arrive at `POST /api/v1/webhooks/sslcommerz/` (throttle scope `webhook`, `AllowAny`, verification only inside the task).
3. Both paths create `WebhookEvent(provider, event_key=tran_id)` — uniqueness makes retries idempotent — dispatch `process_payment_event`, and answer `200 {"status": "received"}` immediately.
4. The task calls `gateway.verify(payload)`; on success within one atomic transaction: mark `PaymentRecord(succeeded, val_id)`, set `subscription.plan`, `status="active"`, `current_period_start=now`, `current_period_end=now + plan interval` (extended from the previous `current_period_end` when renewing early), clear `cancel_at_period_end`. Failure/cancellation marks the payment record and leaves subscription state untouched.
5. The same path handles renewals: a success while `active` extends the period; a success while `expired/past_due/cancelled` re-activates.

Hosted checkouts cannot auto-charge stored cards, so renewals are owner-initiated (checkout again) assisted by the reminder task.

## 9. API surface (matches `docs/API_ENDPOINTS.md` §9–§10)

| Method | Path | Auth | Permission gate |
|---|---|---|---|
| `GET` | `/api/v1/billing/plans/` | any member | exempt from subscription lock |
| `GET` | `/api/v1/billing/subscription/` | any member | exempt |
| `POST` | `/api/v1/billing/checkout/` | any member | exempt |
| `POST` | `/api/v1/billing/subscription/cancel/` | any member | exempt — sets `cancel_at_period_end` |
| `POST` | `/api/v1/billing/mock-pay/<session_key>/` | none (mock gateway only) | exempt — simulates the hosted checkout |
| `POST` | `/api/v1/webhooks/<provider>/` | none (payload verified in task) | exempt — provider is `mock` today, `sslcommerz` later |

The four billing routes plus mock-pay live in `apps/billing/urls.py`; the provider-parameterised webhook route is wired directly in `fish_record/urls.py`. Login and register responses also embed the `subscription` summary so clients can render the paywall without an extra round trip.

## 10. Admin (`apps/billing/admin.py`, Jazzmin)

- **Plan**: full CRUD, list shows price/interval/limits.
- **SystemSetting**: singleton form — `trial_days`, `trial_enabled`.
- **Subscription**: list filtered by status; readonly core fields; actions:
  - *Extend trial by 7/28 days* (moves `trial_ends_at`, re-arms the ETA task, bumps `trial_extended_count`),
  - *Activate manually* (comp plan + period — sandbox/testing and goodwill),
  - *Cancel immediately* / *Mark expired*.
- **PaymentRecord**: readonly with a *mark succeeded* action for sandbox testing; **WebhookEvent**: readonly audit.
- Jazzmin icons/order entries added for the new models (billing section already appears in `order_withpect_to` — extend it).

## 11. Settings & env additions

```
TRIAL_DAYS=28                        # fallback when the SystemSetting row is missing
BILLING_GATEWAY=mock                 # mock | sslcommerz (future)
# existing: SUBSCRIPTION_GRACE_PERIOD_DAYS (past_due grace only)
# future, when BILLING_GATEWAY=sslcommerz:
# SSLCOMMERZ_STORE_ID / SSLCOMMERZ_STORE_PASSWORD / SSLCOMMERZ_SANDBOX
```

## 12. Migration & rollout order

1. Models + migrations (SystemSetting, Plan + seed data migration, Subscription, PaymentRecord, WebhookEvent).
2. Backfill migration: create `Subscription(trialing)` for every existing `Organization`, with `trial_ends_at = created_at + trial_days` — existing orgs older than the trial window get `expired` immediately (they've had the free product so far).
3. Permission rework + attach to trading/tenants views.
4. Registration hook + Celery tasks + beat schedule.
5. Billing views/serializers/URLs + webhook view.
6. Admin registrations.
7. Docs update (`API_ENDPOINTS.md`).

## 13. Resolved decisions

1. **Trial lock strictness** — trial expiry locks reads and writes immediately; the `past_due` grace applies only to lapsed paid subscriptions.
2. **Payment provider** — mock gateway ships first (`BILLING_GATEWAY=mock`); bKash/Nagad/SSLCommerz slot in behind the same `BaseGateway` interface later.
3. **Existing organizations** — backfilled as trialing from `created_at`; orgs older than the trial window roll out already `expired`.
4. **Trial length changes** — admin edits apply to new registrations; per-org adjustment is the extend-trial admin action.

## 14. Verified behaviour

An end-to-end smoke run (temporary SQLite settings) confirmed: registration returns a 28-day `trialing` subscription with `locked=false`; party creation succeeds while trialing; after `expire_trial` runs, `GET` and `POST /api/v1/parties/` return HTTP 402 `subscription_required` while `/billing/subscription/`, `/billing/plans/` and login remain reachable; `checkout` + mock-pay flips the subscription to `active` with `locked=false` and restores feature access; replaying the same webhook payload is a no-op; `scan_subscriptions` completes as a safe no-op.

## 15. Notifications

Billing lifecycle events surface as universal in-app notifications through
`apps.notifications`: `welcome_trial` (registration), `trial_ending` and
`renewal_due` (daily reminder task), `subscription_locked` (every lock
transition), `payment_succeeded` / `payment_failed` (payment outcomes) and
`cancellation_scheduled`. Company-authored `Announcement` rows broadcast to all
active users from Django admin (immediate action plus a daily sweep) and read
notifications are pruned after 90 days. Notification rows are deduplicated per
recipient (`recipient` + `dedupe_key` unique), reminder tasks dedupe per
subscription per day, and the feed endpoints (`/api/v1/notifications/…`) are
exempt from the subscription lock so locked orgs still see billing messages.

## 16. Subscription audit log + HTML page

`apps/billing/signals.py` (registered from `BillingConfig.ready()`) audits every
`Subscription` save: `pre_save` stashes the previous status/plan, `post_save`
writes a `SubscriptionLog` row whenever the status or plan actually changed
(creation included). The running Celery task is detected from
`celery.current_task`, so each row records `source` (`task` / `webhook` /
`admin` / `system`) plus the task's name and id — `expire_trial`,
`scan_subscriptions` and `process_payment_event` are all identifiable in the
trail. No service code participates; the funnel stays signal-only.

The log is visible two ways: a readonly Jazzmin model admin
(**Billing ▸ Subscription logs**) and a standalone staff-only HTML page at
`/billing/logs/` (`apps/billing/log_views.py`, template
`apps/billing/templates/billing/subscription_log.html`). The page shows total /
locked (`new_status=expired`) / activated (`new_status=active`) summary cards,
the chronological change trail with old → new status badges and the responsible
task, and filters by organization id, change type (`locked` / `activated`) and
source, paginated 50 per page.
