# Fish Record — Mobile App Development Brief

> Hand this document to your app-development AI agent as the single source of truth
> for integrating with the Fish Record backend API. It is self-contained: the agent
> should not need any other backend documentation to build the app.

---

## 1. Product context

Fish Record is a commission-based wholesale fish trading ledger, used in Bangladesh.
The business flow it supports:

1. An **organization** (tenant) registers with an owner account.
2. Staff record **sales**: a *seller* (fisherman/arat owner's supplier) sells fish
   to a *buyer* through the organization. The organization earns a **commission**.
3. Commission and any configured **additional costs** are deducted from the sale's
   gross total to produce the **net payable to the seller**.
4. Staff can record **payments/adjustments** per party; every party has a running
   **transaction ledger**.
5. Staff can print or download a **seller slip** (PDF) for a given date and shift.

Users can belong to the organization as `owner`, `manager`, or `staff`.
Role gates are listed per endpoint below; when the app calls an endpoint the user's
role does not permit, the API returns `403` with the standard error envelope.

## 2. Base configuration

| Item | Value |
|---|---|
| Base URL | `https://<your-backend-host>/api/v1/` (dev: `http://<host>:8000/api/v1/`) |
| Auth scheme | `Authorization: Bearer <access_token>` (JWT) |
| Access token lifetime | **365 days** |
| Refresh token lifetime | **365 days** |
| Content type | `application/json` (all endpoints except PDF downloads) |
| Pagination | `?page=1&page_size=25` (max 100) on all list endpoints |
| Locale | Labels inside error messages are Bangla/English; dates are `YYYY-MM-DD`; timezone is Asia/Dhaka |

### Standard error envelope

Every error response has this shape — build UI handling around `error.code`:

```json
{
  "error": {
    "code": "validation_error",
    "message": "human readable message",
    "fields": { "seller": "field-specific message" }
  }
}
```

Common codes: `validation_error`, `missing_params`, `not_found`,
`no_active_account`, `already_cancelled`, `file_missing`,
`subscription_required`, `plan_limit_exceeded`, `no_active_subscription`.

HTTP status semantics: `400` validation, `401` unauthenticated, `403` wrong role,
`404` missing resource, `402` subscription/plan limits (billing features).

## 3. Auth

### POST `/auth/register/` — public

Creates a User + Organization + owner Membership atomically. Returns tokens
immediately (user is logged in on register).

```json
{
  "email": "owner@example.com",
  "full_name": "মালিক",
  "password": "secret123",
  "org_name": "মেসার্স রহিম ট্রেডিং",
  "address": "১২৩, পুরান ঢাকা",
  "postal_code": "1000"
}
```

`address` and `postal_code` are optional. Response `201`:

(register and login responses also include `"unread_notifications": <count>` —
the notification badge for §13.)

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
  },
  "unread_notifications": 1
}
```

Registration also creates a **28-day free trial subscription** (backend-managed).
`subscription.locked` is the client-side paywall flag — see §12; login responses
have the same shape including `unread_notifications` (§13).

`400` with `fields.email` when the email is already registered.

### POST `/auth/login/` — public

`{ "email": "...", "password": "..." }` → same response shape as register
(`access`, `refresh`, `user`, `subscription`). Throttled ~10/min per IP — handle `429`.

### POST `/auth/refresh/` — public

`{ "refresh": "<token>" }` → new `access` + new `refresh` (rotation; old refresh
is blacklisted). **Store only the latest refresh token.**

### POST `/auth/logout/` — auth required

`{ "refresh": "<token>" }` → `204`. Blacklists the refresh token.

### Token strategy for the app

Tokens last 365 days, but the app must still handle `401`: on any `401`, try
refresh; if refresh fails, force re-login. Send the token on every request.

## 4. Organization

### GET `/organization/`

Current user's organization:

```json
{
  "id": 1, "name": "মেসার্স রহিম ট্রেডিং", "slug": "rahim-trading",
  "address": "১২৩, পুরান ঢাকা", "postal_code": "1000",
  "is_active": true, "created_at": "2026-01-01T10:00:00+06:00"
}
```

## 5. Parties (sellers and buyers)

| Method | Endpoint | Roles |
|---|---|---|
| GET | `/parties/` | all |
| POST | `/parties/` | owner, manager |
| GET | `/parties/{id}/` | all |
| PATCH | `/parties/{id}/` | owner, manager |
| GET | `/parties/{id}/ledger/` | all |
| GET | `/parties/{id}/transactions/` | all |
| POST | `/parties/{id}/transactions/` | owner, manager |

**List filters:** `type=seller|buyer`, `is_active=true|false`,
`search=<name or phone>`, pagination params.

**Party object:**

```json
{
  "id": 1, "type": "seller", "name": "আব্দুর রহিম", "phone": "01711000000",
  "address": "ঢাকা", "credit": "1500.00", "debit": "0.00",
  "is_active": true, "created_at": "..."
}
```

`credit`/`debit` are read-only running balances maintained by the backend — never
send them in create/update. Create only sends `type`, `name`, `phone`, `address`.

### Ledger — GET `/parties/{id}/ledger/?date_from=&date_to=`

Chronological mixed list of sale entries and payments with `running_balance`:

```json
{
  "count": 42, "next": null, "previous": null,
  "results": [
    { "entry_type": "sale",     "date": "2026-06-01", "description": "ইলিশ মাছ — 50 kg", "amount": "25000.00", "running_balance": "25000.00" },
    { "entry_type": "payment",  "date": "2026-06-02", "description": "নগদ পরিশোধ",     "amount": "-10000.00", "running_balance": "15000.00" }
  ]
}
```

The transaction endpoints under `/parties/{id}/transactions/` are the structured
equivalent — see §8.

## 6. Products

| Method | Endpoint | Roles |
|---|---|---|
| GET | `/products/` | all |
| POST | `/products/` | owner, manager |
| GET | `/products/{id}/` | all |
| PATCH | `/products/{id}/` | owner, manager |

Object: `{ "id": 1, "name": "ইলিশ মাছ", "is_active": true }`. Quantities are kg.

## 7. Sales

| Method | Endpoint | Roles |
|---|---|---|
| GET | `/sales/` | all |
| POST | `/sales/` | all |
| GET | `/sales/{id}/` | all |
| PATCH | `/sales/{id}/` | owner, manager |
| POST | `/sales/{id}/cancel/` | owner, manager |
| GET | `/sales/seller-printout/` | all (JSON) |
| GET | `/sales/seller-printout-pdf/` | all (PDF stream) |
| POST | `/sales/save-slip/` | all (generate + store PDF) |
| GET | `/sales/saved-slips/` | all |
| GET | `/sales/saved-slips/{id}/download/` | all |
| POST | `/sales/bulk-commission-override/` | all |
| POST | `/sales/bulk-add-shift-costs/` | all |
| GET | `/sales/shift-costs/` | all |

### Sale object (responses)

```json
{
  "id": 1,
  "seller": 1, "seller_name": "আব্দুর রহিম",
  "buyer": 2, "buyer_name": "করিম ব্রাদর্স",
  "product": 1, "product_name": "ইলিশ মাছ",
  "sale_date": "2026-12-10",
  "shift": "সকাল",
  "quantity": "50.000",
  "price_per_kg": "500.00",
  "total": "25000.00",
  "commission_override": null,
  "commission": "1250.00",
  "additional_costs_total": "100.00",
  "net_to_seller": "23650.00",
  "is_cancelled": false, "cancelled_at": null,
  "created_by": 1, "created_at": "..."
}
```

Field rules the app must respect:

- `total`, `commission`, `additional_costs_total`, `net_to_seller` are **computed
  server-side** — never send them; display them only.
- `sale_date` optional — defaults to today (Asia/Dhaka).
- `shift` is **free text** (max 100 chars), e.g. `"সকাল"`, `"morning"`,
  `"6টা-10টা"`. Provide a shift input with recent-shift suggestions; do not
  hardcode a fixed choice list.
- `commission_override` optional per sale: send an amount to pin that sale's
  commission; send `null` to return to org-rate auto-calculation.

### Create sale — id OR name resolution

For seller, buyer, and product the API accepts **either** an id **or** a name.
If a name is given and no match exists in the organization, the party/product is
created automatically. ID wins when both are sent. All of `seller`/`seller_name`,
`buyer`/`buyer_name`, `product`/`product_name` may each be omitted entirely.

```json
{
  "seller_name": "আব্দুর রহিম",
  "buyer_name": "করিম ব্রাদর্স",
  "product_name": "ইলিশ মাছ",
  "shift": "সকাল",
  "quantity": "50",
  "price_per_kg": "500",
  "commission_override": "800.00"
}
```

Recommended app UX: free-text inputs with autocomplete from existing
sellers/buyers/products; fall back to name-based creation for new entries.

### Edit sale — PATCH `/sales/{id}/`

Owner/manager only. Send any subset of `seller`/`seller_name`, `buyer`/`buyer_name`,
`product`/`product_name`, `sale_date`, `shift`, `quantity`, `price_per_kg`,
`commission_override` (nullable). The backend recomputes financials and adjusts
party balances/transaction entries by the diff — the app should refresh any
party balance and transaction lists it has cached after a successful edit.

### List filters — GET `/sales/`

`seller`, `buyer`, `product` (ids), `date_from`, `date_to`, `is_cancelled`,
`shift` (exact free-text match), pagination.

### Cancel — POST `/sales/{id}/cancel/`

No body. Response is the updated sale with `is_cancelled: true`. `400` when
already cancelled. Balances are reversed server-side.

### Bulk commission override — POST `/sales/bulk-commission-override/`

Applies to **all non-cancelled sales** of one `date` + `shift`. Exactly one of
three modes per call:

```json
// mode "flat" — 500 total split equally across the shift's sales
{ "date": "2026-12-10", "shift": "সকাল", "commission_override": "500.00" }

// mode "percentage" — each sale gets 7.5% of its own total
{ "date": "2026-12-10", "shift": "সকাল", "commission_rate": "7.50" }

// mode "auto" — clear overrides, org rate applies again
{ "date": "2026-12-10", "shift": "সকাল", "commission_override": null }
```

Response contains `updated_count`, `mode`, and the applied value. `404` when no
sales exist for that date + shift. UI hint: confirm with the user before bulk
changes since it affects every sale in the shift.

### Slip printouts

- JSON: GET `/sales/seller-printout/?seller=<id>&date=<YYYY-MM-DD>` with optional
  `shift`, `sale_ids=1,2,3`, `time_from`/`time_to` (`HH:MM`). Response contains
  `seller`, `date`, `shift`, `sales[]`, and `totals` (`gross_total`,
  `commission_total`, `additional_costs_total`, `net_total`,
  `total_quantity_kg`).
- PDF stream: GET `/sales/seller-printout-pdf/` — same params; returns
  `application/pdf` as an attachment. Download as a blob:

```javascript
const res = await fetch(`${BASE}/sales/seller-printout-pdf/?seller=${id}&date=${d}`, {
  headers: { Authorization: `Bearer ${token}` }
});
const blob = await res.blob();
window.open(URL.createObjectURL(blob));
```

- Save server-side: POST `/sales/save-slip/?seller=&date=[&shift=][&sale_ids=]`
  returns `201` with a `SavedSlip` record including `file_url`.
- List saved slips: GET `/sales/saved-slips/?seller=&date=&shift=&page=`.
- Download a saved slip: GET `/sales/saved-slips/{id}/download/` → PDF stream.

Known limitation to communicate to users: **PDF text is rendered with built-in
Helvetica — Bangla glyphs will not render correctly in PDFs yet.** JSON endpoints
return Bangla fine.

### Shift costs — POST `/sales/bulk-add-shift-costs/`

Adds one or more named costs to one `date` + `shift`; totals are split equally
across that batch's sales and each sale's `additional_costs_total` /
`net_to_seller` are recomputed:

```json
{
  "date": "2026-12-10",
  "shift": "সকাল",
  "costs": [
    { "name": "শ্রমিক মজুরি", "amount": "300.00" },
    { "name": "পরিবহন",       "amount": "200.00" }
  ]
}
```

Review existing costs first with GET `/sales/shift-costs/?date=&shift=` —
repeated calls accumulate.

## 8. Transactions (party ledger entries)

| Method | Endpoint | Roles |
|---|---|---|
| GET | `/parties/{id}/transactions/` | all |
| POST | `/parties/{id}/transactions/` | owner, manager |
| GET | `/parties/{id}/transactions/{tid}/` | all |
| GET | `/transactions/` | all (all parties) |

Transaction object:

```json
{
  "id": 1, "party": 1, "party_name": "আব্দুর রহিম", "party_type": "seller",
  "entry_type": "sale", "amount": "23650.00", "date": "2026-12-10",
  "description": "ইলিশ মাছ — 50.000 kg", "reference_note": "",
  "payment_method": "", "sale": 3, "created_by": 1, "created_at": "...",
  "running_balance": "23650.00"
}
```

- `entry_type`: `sale` (auto-created), `payment`, `adjustment`.
- `amount` sign: positive = credit to the party; negative = payment/charge that
  reduces what the party is owed.
- `payment_method`: `cash`, `bank`, `bkash`, `nagad`, `other`.
- `running_balance` is present on list responses only.

Record a payment:

```json
POST /parties/{id}/transactions/
{
  "entry_type": "payment",
  "amount": "-10000.00",
  "payment_method": "bkash",
  "reference_note": "TXN-001",
  "description": "আংশিক পরিশোধ"
}
```

`entry_type` defaults to `payment`; `date` defaults to today; `sale` entries
cannot be created manually. Lists accept `entry_type`, `date_from`, `date_to`,
`party` (global list) plus pagination.

## 9. Config (commission rate)

| Method | Endpoint | Roles |
|---|---|---|
| GET | `/config/` | owner, manager |
| PATCH | `/config/` | owner |

```json
GET /config/          → { "id": 1, "commission_rate": "5.00", "updated_at": "..." }
PATCH /config/ {"commission_rate": "7.50"}   → updated object
```

This is the org-wide default rate used by sales that have no
`commission_override`.

## 10. Additional costs (org-level, always applied)

| Method | Endpoint | Roles |
|---|---|---|
| GET | `/costs/` | all |
| POST | `/costs/` | owner, manager |
| PATCH | `/costs/{id}/` | owner, manager |
| DELETE | `/costs/{id}/` | owner, manager |

Object: `{ "id": 1, "name": "বাজার ফি", "cost_type": "flat" | "percentage", "amount": "50.00", "is_active": true, "created_at": "..." }`.

`flat` deducts a fixed amount from every sale; `percentage` deducts a percent of
the sale's total. Org-level costs apply to every sale; per-shift costs (§7) are
one-off additions for a date + shift batch.

## 11. Implementation checklist for the app agent

1. Auth layer: register/login/refresh/logout screens and an HTTP client that
   attaches the Bearer token and transparently refreshes on `401`.
2. Global error handling keyed on the `error.code` envelope, including `429`
   throttle handling on login.
3. Screens / flows, in priority order:
   - Login → organization home.
   - Sale entry form: seller/buyer/product inputs with id-or-name resolution and
     autocomplete, free-text shift with suggestions, quantity/price, optional
     per-sale commission override.
   - Sales list with filters (date range, shift, seller/buyer) and a detail view
     with edit (owner/manager) and cancel actions.
   - Party lists (sellers/buyers tabbed), party detail with ledger and
     transactions; payment recording form.
   - Shift commission override screen (pick date + shift, choose flat/percent/
     revert mode).
   - Shift cost screen (list existing, add multiple named costs).
   - Slip generation: JSON preview, PDF download, save-slip, saved-slips list
     with re-download.
   - Settings: organization view, commission-rate editor (owner).
4. Respect roles in UI: hide/disable owner/manager-only actions (party create,
   party edit, sale edit/cancel, payment record, cost create/edit/delete,
   commission config) for staff users.
5. All money values arrive as **strings** of decimal numbers — parse with
   decimal-safe handling, do not use binary floats for arithmetic.
6. Cache invalidation: after sale create/edit/cancel, bulk overrides, shift-cost
   additions, or payment recording, refresh affected party balances and
   transaction lists — balances change server-side.
7. Subscription handling: intercept HTTP `402` globally — `subscription_required`
   routes to the paywall, `plan_limit_exceeded` shows an upgrade prompt. Seed the
   paywall decision from `subscription.locked` in the login/register response and
   refetch `GET /billing/subscription/` after purchases. Full spec:
   `docs/SUBSCRIPTION_APP_CHANGES.md`.
8. Notifications: render the badge from `unread_notifications` in auth payloads,
   implement the notification feed/read endpoints of §13, and surface
   `subscription_locked` / `payment_succeeded` codes prominently.

## 12. Subscription & paywall

Every organization runs on a subscription: a 28-day trial from registration,
then full lock (feature endpoints — reads included — return `402`
`subscription_required`) until a package is bought. Billing endpoints
(`GET /billing/plans/`, `GET /billing/subscription/`,
`POST /billing/checkout/`, `POST /billing/subscription/cancel/`) are open to
**every member role** (owner, manager, staff) and stay reachable while locked.
Purchases currently use a mock gateway: call the returned `payment_url`
(POST `{"outcome": "success"}`) to complete a test purchase; the real gateway
swap will not change this flow.

### 12.1 Subscription block (login/register + `GET /billing/subscription/`)

```json
{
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
```

- `status`: `trialing` → full access until `trial_ends_at`, then hard lock;
  `active` → full until `current_period_end`; `past_due` → full during grace
  (paid plans only, urge renewal); `cancelled` → full until
  `current_period_end`; `expired` → locked.
- `locked` is the authoritative paywall flag regardless of `status`;
  `days_remaining` is trial days while `trialing`, period days once `active`.

### 12.2 Billing endpoints (all roles, never blocked)

| Method | Path | Purpose |
|---|---|---|
| GET | `/billing/plans/` | `{"count": n, "results": [ {id, code, name, price, currency, billing_interval, max_users, max_sales_per_month, features, is_active, sort_order} ]}`; `max_sales_per_month: null` = unlimited |
| GET | `/billing/subscription/` | subscription block (§12.1) — refetch after payments/402s/app resume |
| POST | `/billing/checkout/` | body `{ "plan_id": 2 }` → `{payment_url, session_key, tran_id, amount, currency, gateway}` |
| POST | `/billing/subscription/cancel/` | no body; only when `active`; returns block with `cancel_at_period_end: true`; `400 no_active_subscription` otherwise |

Purchase flow: plans → checkout → POST `payment_url` with body
`{"outcome": "success"}` (`failed`/`cancelled` test the failure path) → response
carries `payment_status: "succeeded"` plus the fresh subscription block →
replace cached block, dismiss paywall, resume normal flows. With a real gateway,
`payment_url` becomes a hosted web page: open it in a webview and poll
`GET /billing/subscription/` until `locked: false`.

### 12.3 Lock handling rules

- Intercept HTTP `402` in the shared HTTP client: `subscription_required` →
  paywall route; `plan_limit_exceeded` → upgrade prompt (monthly sale cap hit).
- Reads fail too — GET lists can 402. The lock is organization-wide: staff and
  manager accounts get the same 402. `/auth/*`, `/organization/`, and
  `/billing/*` always remain callable.
- Never gate features client-side only; the trial window is enforced by
  backend background jobs.
- UX: trial banner from `days_remaining`, plans/purchase screen, settings view
  of plan + period end with cancel action (confirmation: access continues until
  the period end date).

Full payloads and UX guidance: `docs/SUBSCRIPTION_APP_CHANGES.md`.


## 13. Notifications

Every user has an in-app notification feed (billing/subscription lifecycle
messages and company announcements). These endpoints are **never blocked** by
the subscription lock; any authenticated member may call them.

| Method | Path | Roles | Purpose |
|---|---|---|---|
| GET | `/notifications/` | all | paginated feed; filters `is_read`, `kind`, `code` |
| GET | `/notifications/unread-count/` | all | badge counter → `{"count": n}` |
| POST | `/notifications/{id}/read/` | all | mark one read; returns the updated object |
| POST | `/notifications/read-all/` | all | clear the badge → `{"updated": n}` |

Auth payloads carry `"unread_notifications": <count>` — render the badge from
that and refresh it from `unread-count` after visiting the feed.

Notification object:

```json
{
  "id": 4, "kind": "subscription", "code": "subscription_locked",
  "title": "সাবস্ক্রিপশন মেয়াদোত্তীর্ণ",
  "body": "আপনার ট্রায়াল/প্যাকেজের মেয়াদ শেষ। ব্যবহার চালিয়ে যেতে একটি প্যাকেজ কিনুন।",
  "severity": "critical", "action_url": "/billing/plans/", "data": {},
  "organization": 1, "is_read": false, "read_at": null,
  "created_at": "2026-12-20T13:12:17+06:00"
}
```

Codes to expect: `welcome_trial`, `trial_ending`, `subscription_locked`,
`renewal_due`, `cancellation_scheduled`, `payment_succeeded`, `payment_failed`,
`announcement`. `kind` groups them (`subscription`, `billing`, `announcement`,
`system`) and `severity` is `info` | `warning` | `critical` — style badges and
alerts accordingly. `action_url` is a deep-link hint inside the app (e.g. open
the paywall plans screen for `subscription_locked`).
