# Subscription Changes — App Developer Handoff

> Everything the mobile app needs to know about the subscription system that
> shipped to the backend. Read together with `docs/APP_AGENT_PROMPT.md`.
> Affected API surface: `/api/v1/…` with JWT auth as everywhere else.

---

## 1. What changed in one paragraph

Every organization now has a **subscription**. New registrations get a
**28-day free trial** (admin-adjustable on the backend). While the trial runs,
the app behaves exactly as before. When the trial ends without a purchased
package, the whole organization is **locked**: every feature endpoint — parties,
sales, transactions, config, costs, slips — returns **HTTP 402** for **reads as
well as writes**. Login/refresh/logout, `/organization/`, and all `/billing/`
endpoints keep working so the app can show a paywall and let any member (owner,
manager, or staff) buy a package. Buying a package re-unlocks everything
immediately for the whole organization.

## 2. New/changed response payloads

### 2.1 `POST /auth/register/` and `POST /auth/login/`

Both responses now include a `subscription` block alongside `user`:

```json
{
  "access": "<jwt>",
  "refresh": "<jwt>",
  "user": { "id": 1, "email": "owner@example.com", "full_name": "মালিক" },
  "subscription": {
    "status": "trialing",
    "plan": null,
    "plan_name": null,
    "trial_ends_at": "2027-01-13T10:00:00Z",
    "current_period_start": null,
    "current_period_end": null,
    "cancel_at_period_end": false,
    "locked": false,
    "days_remaining": 28
  }
}
```

Store this block at login/register. **`subscription.locked` is the single flag
that switches the app into paywall mode.** `days_remaining` is an integer
(days left in trial while `trialing`; days left in the paid period once
`active`).

### 2.2 `GET /billing/subscription/` — always callable

Returns the same block (without envelope) — refetch it after payment events or
any time you need fresh state:

```json
{
  "status": "active",
  "plan": "pro",
  "plan_name": "প্রো",
  "trial_ends_at": null,
  "current_period_start": "2026-12-16T12:00:00Z",
  "current_period_end": "2027-01-15T12:00:00Z",
  "cancel_at_period_end": false,
  "locked": false,
  "days_remaining": 30
}
```

### 2.3 Status semantics

| `status` | Access | Meaning for the app |
|---|---|---|
| `trialing` | Full until `trial_ends_at`, then hard lock | show trial banner with `days_remaining` |
| `active` | Full | show plan name + days until `current_period_end` |
| `past_due` | Full during grace (paid plans only) | urge renewal |
| `cancelled` | Full until `current_period_end` | show "cancels on <date>", offer reactivation |
| `expired` | Locked | paywall |

`locked: true` can occur with status `expired` (trial over or plan elapsed) —
treat it as the authoritative lock signal regardless of `status`.

## 3. New endpoints

Base path `/api/v1/billing/`. None of them is ever blocked by the lock.

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/billing/plans/` | any authenticated user | package list for the paywall |
| GET | `/billing/subscription/` | any authenticated user | current subscription block |
| POST | `/billing/checkout/` | any authenticated user | start a purchase/renewal |
| POST | `/billing/subscription/cancel/` | any authenticated user | schedule cancellation at period end |
| POST | `/billing/mock-pay/<session_key>/` | no auth (mock gateway only) | simulate the hosted checkout completing |
| POST | `/webhooks/<provider>/` | no auth (backend/gateway use) | gateway callback — the app never calls this |

All four `/billing/*` member endpoints accept **any role** (owner, manager,
staff) and are never blocked by the lock.

### 3.1 `GET /billing/plans/`

```json
{
  "count": 2,
  "results": [
    {
      "id": 1, "code": "basic", "name": "বেসিক", "price": "500.00", "currency": "BDT",
      "billing_interval": "monthly", "max_users": 3, "max_sales_per_month": 500,
      "features": ["parties", "sales", "payments"], "is_active": true, "sort_order": 10
    },
    {
      "id": 2, "code": "pro", "name": "প্রো", "price": "1500.00", "currency": "BDT",
      "billing_interval": "monthly", "max_users": 20, "max_sales_per_month": null,
      "features": ["parties", "sales", "payments", "reports", "api"], "is_active": true, "sort_order": 20
    }
  ]
}
```

`max_sales_per_month: null` means unlimited. Render `price` as a decimal string
(BDT).

### 3.2 `POST /billing/checkout/`

Request `{ "plan_id": 2 }` (any authenticated member — staff and managers may also purchase). Response:

```json
{
  "payment_url": "https://<host>/api/v1/billing/mock-pay/7f4ee67afbea40f9/",
  "session_key": "7f4ee67afbea40f9acdc2b20267000e3",
  "tran_id": "TXN-9096B689D9B140F4",
  "amount": "1500.00",
  "currency": "BDT",
  "gateway": "mock"
}
```

The backend currently runs the **mock gateway** (`BILLING_GATEWAY=mock`). `payment_url`
is the "hosted checkout" — see §4 for the dev flow. When the backend switches to
SSLCommerz later, this same field will contain the hosted payment page URL and
nothing else in the app flow changes.

### 3.3 `POST /billing/subscription/cancel/`

No body. Only for `status: "active"`. Any authenticated member may call it. Returns the updated subscription block with
`cancel_at_period_end: true` — access continues until `current_period_end`.
`400` (`no_active_subscription`) otherwise.

### 3.4 `POST /billing/mock-pay/<session_key>/`

Mock gateway only — simulates the hosted checkout completing and runs the real
payment pipeline. Request body `{ "outcome": "success" }` (`success` |
`failed` | `cancelled`). Response:

```json
{
  "status": "received",
  "payment_status": "succeeded",
  "subscription": { "status": "active", "locked": false },
  "duplicate_event": false
}
```

On `success` the organization is unlocked immediately for the plan's period.
`failed`/`cancelled` only mark the payment record — the subscription stays as
it was.

## 4. Purchasing a package (dev flow with the mock gateway)

1. Optionally gate the purchase screen by role in your UI if you want billing decisions to be owner-only — the API itself accepts any member (owner, manager, or staff).
2. Show plans from `GET /billing/plans/`.
3. `POST /billing/checkout/` with the chosen `plan_id`.
4. Open `payment_url`. With the mock gateway this is an API endpoint the app calls
   directly (POST, no auth required in dev):

   ```json
   POST {payment_url}
   { "outcome": "success" }
   ```

   `outcome` is `success` | `failed` | `cancelled` (use `failed` to test the
   failure path in the UI). Response:

   ```json
   {
     "status": "received",
     "payment_status": "succeeded",
     "subscription": { "status": "active", "locked": false, "...": "..." },
     "duplicate_event": false
   }
   ```

5. On `payment_status: "succeeded"`, replace your cached subscription block with
   the returned `subscription`, dismiss the paywall, and resume normal flows.
   The unlock is effective immediately.
6. When the real gateway is enabled, step 4 becomes "open the hosted payment URL
   in a webview / system browser and poll `GET /billing/subscription/` (or refetch
   on app resume) until `locked: false`".

## 5. The lock — global HTTP handling

Add this to the shared HTTP client, before per-screen error handling:

- **HTTP 402, `error.code = "subscription_required"`** → organization is locked.
  Discard cached feature screens and route to the paywall screen (any member can
  purchase a package directly from there).
- **HTTP 402, `error.code = "plan_limit_exceeded"`** → subscription is fine but
  a plan cap was hit (currently monthly sale count). Show an upgrade prompt
  instead of a paywall.

Notes:

- Reads fail too (GET lists included) — do not assume GETs always succeed.
- The lock is **organization-wide**: manager and staff users of a locked org get
  402 on feature endpoints just like the owner.
- Always-reachable endpoints even when locked: `/auth/*`, `/organization/`,
  everything under `/billing/`.
- Trial expiry is enforced server-side (background task); the app cannot prevent
  or bypass it client-side. Never gate features only client-side — always handle
  the 402.

## 6. Recommended app UX

1. **Post-login router**: read `subscription.locked` from the login/register
   response. `false` → normal home. `true` → paywall route directly.
2. **Trial banner** while `status == "trialing"`: "ফ্রি ট্রায়াল চলছে — N দিন বাকি"
   using `days_remaining`, with a "প্যাকেজ কিনুন" action opening the plans screen.
3. **Plans screen**: list from `/billing/plans/`, confirm → checkout → payment
   flow (§4) → update subscription block → unlock.
4. **Account/settings screen**: current plan (`plan_name`), period end
   date (`current_period_end`), and a cancel action calling
   `/billing/subscription/cancel/` with a confirmation dialog ("access continues
   until <date>").
5. **Refetch points**: after any 402, after payment completion, and on app
   resume; `GET /billing/subscription/` is cheap and always available.
6. Money fields (`price`, `amount`) are decimal strings — parse with
   decimal-safe handling, as with all other backend money values.

## 7. Notifications emitted alongside billing events

Auth payloads also include `"unread_notifications": <count>` (see
`docs/APP_AGENT_PROMPT.md` §13 for the feed endpoints). Codes emitted by this
subscription system:

| `code` | When |
|---|---|
| `welcome_trial` | registration — the 28-day trial has started |
| `trial_ending` | daily job, ≤3 trial days remain |
| `subscription_locked` | trial/plan expiry locked the organization |
| `renewal_due` | daily job, ≤3 period days remain on a paid plan |
| `cancellation_scheduled` | the cancel endpoint was accepted |
| `payment_succeeded` | gateway payment unlocked/renewed the organization |
| `payment_failed` | gateway payment failed or was cancelled |
| `announcement` | company-wide message broadcast from the backend admin |

Treat `subscription_locked` (severity `critical`) as the trigger to open the
paywall immediately if the app is open, and `payment_succeeded` as the cue to
refetch `GET /billing/subscription/` and dismiss the paywall.
