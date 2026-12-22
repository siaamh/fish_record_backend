# API Endpoints Reference

Base URL: `/api/v1/`  
Auth: `Authorization: Bearer <access_token>` (JWT, 15-min TTL)  
Pagination: all list responses are paginated — `?page=1&page_size=25` (max 100)  
Error format:
```json
{
  "error": {
    "code": "string",
    "message": "string",
    "fields": {}
  }
}
```

---

## Table of Contents

1. [Auth](#1-auth)
2. [Organization](#2-organization)
3. [Parties](#3-parties)
4. [Products](#4-products)
5. [Config](#5-config)
6. [Sales](#6-sales)
7. [Transactions](#7-transactions)
8. [Payments](#8-payments)
9. [Billing](#9-billing)
10. [Webhooks](#10-webhooks)
11. [Notifications](#11-notifications)
12. [Schema & Docs](#12-schema--docs)

---

## 1. Auth

| Method | Endpoint | Auth required | Description |
|--------|----------|:---:|-------------|
| `POST` | `/api/v1/auth/register/` | ✗ | Register a new owner + organization |
| `POST` | `/api/v1/auth/login/` | ✗ | Obtain access + refresh tokens |
| `POST` | `/api/v1/auth/refresh/` | ✗ | Rotate refresh token, get new access token |
| `POST` | `/api/v1/auth/logout/` | ✓ | Blacklist the refresh token |

### POST `/api/v1/auth/register/`

**Throttle:** 10 requests / minute per IP

Creates a new `User`, a new `Organization`, and a `Membership` linking the two with role `owner`, all in a single atomic transaction. Returns tokens immediately so the client is logged in after registration.

Request:
```json
{
  "email": "owner@example.com",
  "full_name": "মালিক",
  "password": "secret123",
  "org_name": "মেসার্স রহিম ট্রেডিং",
  "address": "১২৩, পুরান ঢাকা, ঢাকা",
  "postal_code": "1000"
}
```

Response `201 Created`:
```json
{
  "access": "<jwt_access_token>",
  "refresh": "<jwt_refresh_token>",
  "user": {
    "id": 1,
    "email": "owner@example.com",
    "full_name": "মালিক"
  },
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

Registration also creates a trial subscription (28 days by default — editable in Django admin under **Billing ▸ System setting**). `subscription.locked` is the client's single paywall flag.

Error `400` (duplicate email or validation failure):
```json
{
  "error": {
    "code": "validation_error",
    "message": "ইনপুট ডেটা সঠিক নয়।",
    "fields": {
      "email": ["এই ইমেইল ঠিকানা ইতিমধ্যে ব্যবহৃত হয়েছে।"]
    }
  }
}
```

---

### POST `/api/v1/auth/login/`

**Throttle:** 10 requests / minute per IP

Request:
```json
{
  "email": "owner@example.com",
  "password": "secret"
}
```

Response `200 OK`:
```json
{
  "access": "<jwt_access_token>",
  "refresh": "<jwt_refresh_token>",
  "user": {
    "id": 1,
    "email": "owner@example.com",
    "full_name": "মালিক"
  },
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

Error `401`:
```json
{ "error": { "code": "no_active_account", "message": "...", "fields": {} } }
```

---

### POST `/api/v1/auth/refresh/`

Request:
```json
{ "refresh": "<refresh_token>" }
```

Response `200 OK`:
```json
{
  "access": "<new_access_token>",
  "refresh": "<new_refresh_token>"
}
```

---

### POST `/api/v1/auth/logout/`

Request:
```json
{ "refresh": "<refresh_token>" }
```

Response `204 No Content`

---

## 2. Organization

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/organization/` | all | Get current user's organization |

### GET `/api/v1/organization/`

Response `200 OK`:
```json
{
  "id": 1,
  "name": "মেসার্স রহিম ট্রেডিং",
  "slug": "rahim-trading",
  "address": "১২৩, পুরান ঢাকা, ঢাকা",
  "postal_code": "1000",
  "is_active": true,
  "created_at": "2026-01-01T10:00:00+06:00"
}
```

---

## 3. Parties

Parties are sellers or buyers scoped to the current organization.

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/parties/` | all | List parties |
| `POST` | `/api/v1/parties/` | owner, manager | Create a party |
| `GET` | `/api/v1/parties/{id}/` | all | Retrieve a party |
| `PATCH` | `/api/v1/parties/{id}/` | owner, manager | Update a party |
| `GET` | `/api/v1/parties/{id}/ledger/` | all | Party ledger (sales + payments) |

### Query parameters — `GET /api/v1/parties/`

| Param | Type | Description |
|-------|------|-------------|
| `type` | `seller` \| `buyer` | Filter by party type |
| `is_active` | `true` \| `false` | Filter active/inactive |
| `party` | int (comma-separated) | Filter by one or more party IDs (e.g. `party=1` or `party=1,2`) |
| `shift` | string | Filter parties with non-cancelled sales in this exact shift |
| `date` | `YYYY-MM-DD` | Filter parties with non-cancelled sales on this exact date (also scopes `total_shifts` / `shifts`) |
| `date_from` | `YYYY-MM-DD` | Optional start date for date/shift filter and `total_shifts` count |
| `date_to` | `YYYY-MM-DD` | Optional end date for date/shift filter and `total_shifts` count |
| `ordering` | string | Sort order: `total_shifts`, `-total_shifts`, `shift`, `-shift`, `name`, `-name`, `credit`, `-credit`, `debit`, `-debit`, `created_at`, `-created_at` |
| `search` | string | Search by name or phone |
| `page` | int | Page number |
| `page_size` | int | Results per page (max 100) |

### GET `/api/v1/parties/shifts/`

Returns distinct non-blank shift names from non-cancelled sales to populate filter dropdowns.

Optional query params: `date`, `date_from`, `date_to`, `type` (`seller` \| `buyer`).

Response `200 OK`:
```json
{
  "shifts": ["বিকাল", "সকাল"]
}
```

### Party object

```json
{
  "id": 1,
  "type": "seller",
  "name": "আব্দুর রহিম",
  "phone": "01711000000",
  "address": "ঢাকা",
  "credit": "1500.00",
  "debit": "0.00",
  "is_active": true,
  "total_shifts": 3,
  "shifts": ["বিকাল", "সকাল"],
  "created_at": "2026-01-01T10:00:00+06:00"
}
```

> `credit` and `debit` are running balances (Decimal).  
> Do **not** send these in create/update — they are updated only by sale/payment services.

### POST `/api/v1/parties/`

Request:
```json

```

Response `201 Created`: Party object

---

### GET `/api/v1/parties/{id}/`

Returns the party object plus a `shift_summary` showing how many shifts/batches of product were sold for this party (works for both sellers and buyers, excluding cancelled sales).

**Optional query parameters:** `date`, `date_from`, `date_to`, `shift` — filter the `shift_summary` breakdown.

```json
{
  "id": 1,
  "type": "seller",
  "name": "আব্দুর রহিম",
  "phone": "01711000000",
  "address": "ঢাকা",
  "credit": "1500.00",
  "debit": "0.00",
  "is_active": true,
  "created_at": "2026-01-01T10:00:00+06:00",
  "shift_summary": {
    "total_shifts": 3,
    "total_shift_names": 2,
    "total_sales": 7,
    "total_quantity_kg": "245.500",
    "total_amount": "122750.00",
    "shifts": [
      {
        "shift": "সকাল",
        "sales_count": 5,
        "dates_count": 2,
        "total_quantity_kg": "180.500",
        "total_amount": "90250.00"
      }
    ],
    "shift_batches": [
      {
        "date": "2026-12-10",
        "shift": "সকাল",
        "sales_count": 3,
        "total_quantity_kg": "120.000",
        "total_amount": "60000.00"
      }
    ]
  }
}
```

### GET `/api/v1/parties/{id}/ledger/`

Returns all sales and payments for the party (seller or buyer).

**Query parameters:**

| Param | Type | Description |
|-------|------|-------------|
| `date` | `YYYY-MM-DD` | Exact date |
| `date_from` | `YYYY-MM-DD` | Start of date range |
| `date_to` | `YYYY-MM-DD` | End of date range |
| `shift` | string | Filter sales by exact shift name |
| `page` | int | Page number |

Response `200 OK`:
```json
{
  "count": 42,
  "next": "...",
  "previous": null,
  "results": [
    {
      "entry_type": "sale",
      "date": "2026-06-01",
      "description": "ইলিশ মাছ — 50 kg",
      "amount": "25000.00",
      "running_balance": "25000.00"
    },
    {{
  "type": "seller",
  "name": "আব্দুর রহিম",
  "phone": "01711000000",
  "address": "ঢাকা"
}
      "entry_type": "payment",
      "date": "2026-06-02",
      "description": "নগদ পরিশোধ",
      "amount": "-10000.00",
      "running_balance": "15000.00"
    }
  ]
}
```

---

## 4. Products

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/products/` | all | List products |
| `POST` | `/api/v1/products/` | owner, manager | Create a product |
| `GET` | `/api/v1/products/{id}/` | all | Retrieve a product |
| `PATCH` | `/api/v1/products/{id}/` | owner, manager | Update a product |

### Product object

```json
{
  "id": 1,
  "name": "ইলিশ মাছ",
  "is_active": true
}
```

> All quantities are in **kg** — no unit field.

### POST `/api/v1/products/`

Request:
```json
{ "name": "রুই মাছ" }
```

Response `201 Created`: Product object

---

## 5. Config

One row per organization. Owner or manager only.

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/config/` | owner, manager | Get commission config |
| `PATCH` | `/api/v1/config/` | owner, manager | Update commission rate |

### Config object

```json
{
  "id": 1,
  "commission_rate": "5.00"
}
```

> `commission_rate` is a percentage (0–100). Validated server-side.

### PATCH `/api/v1/config/`

Request:
```json
{ "commission_rate": "7.50" }
```

Response `200 OK`: Config object

---

## 6. Sales

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/sales/` | all | List sales |
| `POST` | `/api/v1/sales/` | all | Create a sale |
| `GET` | `/api/v1/sales/{id}/` | all | Retrieve a sale |
| `PATCH` | `/api/v1/sales/{id}/` | owner, manager | Edit a sale |
| `POST` | `/api/v1/sales/{id}/cancel/` | owner, manager | Cancel a sale |
| `GET` | `/api/v1/sales/seller-printout/` | all | Seller daily printout (JSON) |
| `GET` | `/api/v1/sales/seller-printout-pdf/` | all | Seller slip as PDF file |
| `POST` | `/api/v1/sales/save-slip/` | all | Generate + store a slip PDF |
| `GET` | `/api/v1/sales/saved-slips/` | all | List stored slips |
| `GET` | `/api/v1/sales/saved-slips/{id}/download/` | all | Download a stored slip |
| `POST` | `/api/v1/sales/bulk-commission-override/` | all | Override commission for a date + shift |
| `POST` | `/api/v1/sales/bulk-add-shift-costs/` | all | Add named costs to a date + shift batch |
| `GET` | `/api/v1/sales/shift-costs/` | all | List shift costs for a date + shift |

### Query parameters — `GET /api/v1/sales/`

| Param | Type | Description |
|-------|------|-------------|
| `seller` | int | Filter by seller party ID |
| `buyer` | int | Filter by buyer party ID |
| `product` | int | Filter by product ID |
| `party` | int | Filter by seller OR buyer party ID |
| `date` | `YYYY-MM-DD` | Filter by exact sale date |
| `date_from` | `YYYY-MM-DD` | Start of sale date range |
| `date_to` | `YYYY-MM-DD` | End of sale date range |
| `shift` | string | Filter by exact shift name |
| `is_cancelled` | `true` \| `false` | Include/exclude cancelled sales |
| `page` | int | Page number |

### Sale object

```json
{
  "id": 1,
  "seller": 1,
  "seller_name": "আব্দুর রহিম",
  "buyer": 2,
  "buyer_name": "করিম ব্রাদার্স",
  "product": 1,
  "product_name": "ইলিশ মাছ",
  "sale_date": "2026-06-01",
  "quantity": "50.000",
  "price_per_kg": "500.00",
  "total": "25000.00",
  "commission": "1250.00",
  "net_to_seller": "23750.00",
  "is_cancelled": false,
  "cancelled_at": null,
  "created_by": 1,
  "created_at": "2026-06-01T10:30:00+06:00"
}
```

> `total`, `commission`, `net_to_seller` are **computed server-side** — never send them in requests.  
> `commission = total × commission_rate / 100` (ROUND_HALF_UP)  
> `net_to_seller = total − commission`

### POST `/api/v1/sales/`

Accepts either an ID **or** a name for seller, buyer, and product. If a name is given and no match exists in the organization, it is created automatically.

Request (by ID):
```json
{
  "seller": 1,
  "buyer": 2,
  "product": 1,
  "quantity": "50.000",
  "price_per_kg": "500.00"
}
```

Request (by name — auto-creates parties/product if new):
```json
{
  "seller_name": "আব্দুর রহিম",
  "buyer_name": "করিম ব্রাদার্স",
  "product_name": "ইলিশ মাছ",
  "quantity": "50.000",
  "price_per_kg": "500.00"
}
```

> `sale_date` defaults to today (Asia/Dhaka) if omitted. Pass it explicitly to backdate a sale.  
> At least one of `seller`/`seller_name`, `buyer`/`buyer_name`, `product`/`product_name` must be provided — ID takes precedence over name when both are sent.

Response `201 Created`: Sale object

Error `402` (plan limit exceeded):
```json
{
  "error": {
    "code": "plan_limit_exceeded",
    "message": "মাসিক বিক্রয় সীমা অতিক্রম করেছে।",
    "fields": {}
  }
}
```

---

### POST `/api/v1/sales/{id}/cancel/`

No request body required.

Response `200 OK`: Updated Sale object with `is_cancelled: true`

> Reversing the sale also reverses the balance effect on seller and buyer inside a DB transaction.

---

### POST `/api/v1/sales/bulk-commission-override/`

Overwrites the commission on **all non-cancelled sales** for a given `date` across a **single shift**, **multiple shifts**, or **all shifts together** in one call.

**Shift selection (optional):**
- Single shift: `"shift": "সকাল"`
- All shifts on that date: omit `shift`, or pass `"shift": "all"` / `null` / `""`
- Specific multiple shifts: `"shifts": ["সকাল", "বিকাল"]`

**Three modes:**

**1. Flat amount** — deducts the total amount split equally across all matched sales:
```json
{
  "date": "2026-12-10",
  "shift": "all",
  "commission_override": "500.00"
}
```
> If there are 3 sales, each gets `500 / 3 = 166.67` as commission (remainder goes to the last sale).

**2. Percentage** — each sale's commission is computed as X% of its own total:
```json
{
  "date": "2026-12-10",
  "shifts": ["সকাল", "বিকাল"],
  "commission_rate": "7.50"
}
```

**3. Revert to org rate** — clears the override, auto-calculation resumes:
```json
{
  "date": "2026-12-10",
  "shift": "সকাল",
  "commission_override": null
}
```

> Send either `commission_override` (flat) **or** `commission_rate` (%), not both.  
> `commission_rate` takes precedence if both are sent.

Response `200 OK`:
```json
{
  "updated_count": 3,
  "date": "2026-12-10",
  "shift": "all",
  "shifts": ["বিকাল", "সকাল"],
  "mode": "percentage",
  "commission_rate": "7.50",
  "commission_override": null,
  "message": "কমিশন সফলভাবে আপডেট হয়েছে।"
}
```

`mode` values: `flat`, `percentage`, `auto` (reverted to org rate)

Error `404` if no matching sales found.

---

### POST `/api/v1/sales/bulk-add-shift-costs/`

Add one or more named costs to a **single shift**, **multiple shifts**, or **all shifts** on a date. `additional_costs_total` and `net_to_seller` on each affected sale are recomputed automatically.

**Shift selection (optional):**
- Single shift: `"shift": "সকাল"`
- All named shifts on that date: omit `shift`, or pass `"shift": "all"` / `null` / `""`
- Specific multiple shifts: `"shifts": ["সকাল", "বিকাল"]`

**`apply_mode` (optional, default `"split_all"`):**
- `"split_all"`: distributes each cost proportionally by sale count across all target shifts so the total added equals `amount` and every sale gets an equal share (rounding remainder goes to the last shift).
- `"per_shift"`: applies the full `amount` to **each** target shift individually.

Request:
```json
{
  "date": "2026-12-10",
  "shift": "all",
  "apply_mode": "split_all",
  "costs": [
    {"name": "শ্রমিক মজুরি", "amount": "500.00"}
  ]
}
```

> Example (`split_all`): if morning has 3 sales and evening has 2 sales (5 total), morning gets a `ShiftCost` of `300.00` (`100.00`/sale) and evening gets `200.00` (`100.00`/sale).  
> You can call this endpoint multiple times — each call adds new costs on top of existing ones.

Response `201 Created`:
```json
{
  "date": "2026-12-10",
  "shift": "all",
  "shifts": ["বিকাল", "সকাল"],
  "apply_mode": "split_all",
  "sales_updated": 5,
  "costs_added": [
    {"id": 1, "date": "2026-12-10", "shift": "বিকাল", "name": "শ্রমিক মজুরি", "amount": "200.00", "created_by": 1, "created_at": "..."},
    {"id": 2, "date": "2026-12-10", "shift": "সকাল", "name": "শ্রমিক মজুরি", "amount": "300.00", "created_by": 1, "created_at": "..."}
  ]
}
```

Error `404` if no matching sales with named shifts found.

---

### GET `/api/v1/sales/shift-costs/`

List all shift costs for a given date + shift.

**Query parameters:**

| Param | Type | Description |
|-------|------|-------------|
| `date` | `YYYY-MM-DD` | Filter by date |
| `shift` | string | Filter by shift name |

Response `200 OK`:
```json
[
  {"id": 1, "date": "2026-12-10", "shift": "সকাল", "name": "শ্রমিক মজুরি", "amount": "300.00", "created_by": 1, "created_at": "..."},
  {"id": 2, "date": "2026-12-10", "shift": "সকাল", "name": "পরিবহন",       "amount": "200.00", "created_by": 1, "created_at": "..."}
]
```

---

### GET `/api/v1/sales/seller-printout/`

Returns all active (non-cancelled) sales for a seller on a specific date, with aggregated totals. Supports three filtering modes.

**Required parameters:**

| Param | Type | Description |
|-------|------|-------------|
| `seller` | int | Seller party ID |
| `date` | `YYYY-MM-DD` | Sale date |

**Optional filters (use one):**

| Param | Type | Description |
|-------|------|-------------|
| `sale_ids` | string | Comma-separated sale IDs — prints only those specific sales, e.g. `sale_ids=1,2` |
| `time_from` | `HH:MM` | Filter by `created_at` time — start of window, e.g. `time_from=06:00` |
| `time_to` | `HH:MM` | Filter by `created_at` time — end of window, e.g. `time_to=12:00` |

**Usage examples:**

```
# Full day — all sales for seller 1 on that date
GET /api/v1/sales/seller-printout/?seller=1&date=2026-12-10

# Morning batch — by the IDs returned when the sales were recorded
GET /api/v1/sales/seller-printout/?seller=1&date=2026-12-10&sale_ids=1,2

# Morning batch — by time window
GET /api/v1/sales/seller-printout/?seller=1&date=2026-12-10&time_from=06:00&time_to=12:00
```

Response `200 OK`:
```json
{
  "seller": {
    "id": 1,
    "name": "আব্দুর রহিম",
    "phone": "01711000000"
  },
  "date": "2026-06-01",
  "shift": "all",
  "sales": [
    {
      "id": 1,
      "buyer_name": "করিম ব্রাদার্স",
      "product_name": "ইলিশ মাছ",
      "shift": "সকাল",
      "quantity": "50.000",
      "price_per_kg": "500.00",
      "total": "25000.00",
      "commission": "1250.00",
      "additional_costs_total": "110.00",
      "additional_costs": [
        {
          "source": "organization",
          "id": 1,
          "name": "বাজার ফি",
          "cost_type": "flat",
          "rate": "50.00",
          "shift": null,
          "date": null,
          "batch_sales_count": null,
          "total_cost_amount": null,
          "per_sale_amount": "50.00",
          "amount": "50.00"
        },
        {
          "source": "shift",
          "id": 5,
          "name": "শ্রমিক মজুরি",
          "cost_type": "shift",
          "rate": null,
          "shift": "সকাল",
          "date": "2026-06-01",
          "batch_sales_count": 5,
          "total_cost_amount": "300.00",
          "per_sale_amount": "60.00",
          "amount": "60.00"
        }
      ],
      "net_to_seller": "23640.00"
    }
  ],
  "additional_costs": [
    {
      "source": "organization",
      "id": 1,
      "name": "বাজার ফি",
      "cost_type": "flat",
      "rate": "50.00",
      "shift": null,
      "date": null,
      "batch_sales_count": null,
      "total_cost_amount": null,
      "per_sale_amount": "50.00",
      "sales_count": 1,
      "amount": "50.00"
    },
    {
      "source": "shift",
      "id": 5,
      "name": "শ্রমিক মজুরি",
      "cost_type": "shift",
      "rate": null,
      "shift": "সকাল",
      "date": "2026-06-01",
      "batch_sales_count": 5,
      "total_cost_amount": "300.00",
      "per_sale_amount": "60.00",
      "sales_count": 1,
      "amount": "60.00"
    }
  ],
  "totals": {
    "gross_total": "25000.00",
    "commission_total": "1250.00",
    "additional_costs_total": "110.00",
    "net_total": "23640.00",
    "total_quantity_kg": "50.000"
  }
}
```

Error `400` if `seller` or `date` missing.

---

### GET `/api/v1/sales/seller-printout-pdf/`

Same parameters and filtering as `/seller-printout/`, but returns a **PDF file** instead of JSON.

**Parameters:** identical to seller-printout — `seller`, `date` (required); `shift`, `sale_ids`, `time_from`, `time_to` (optional).

```
GET /api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10
GET /api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10&shift=সকাল
GET /api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10&sale_ids=11,12,13
```

**Response:** `200 OK` with `Content-Type: application/pdf` and header:

```
Content-Disposition: attachment; filename="slip_<seller>_<date>[_<shift>].pdf"
```

The PDF contains:

- Organization name (header)
- Seller name, phone, date, shift
- Sales table — buyer, product, quantity, price/kg, total, net per row
- Totals block — total quantity, gross total, commission, additional costs, and **net to seller** highlighted

**Client-side usage note:** Download the file as a blob:

```javascript
const res = await fetch('/api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10', {
  headers: { Authorization: `Bearer ${token}` }
});
const blob = await res.blob();
const url = URL.createObjectURL(blob);
window.open(url); // or share via WhatsApp / print dialog
```

> **Bangla text limitation:** The PDF uses built-in Helvetica fonts, which do not render Bangla glyphs (Bangla names appear as blank/garbled). If Bangla output in the PDF is required, a Unicode font (e.g. Noto Sans Bengali) must be embedded — ask the backend team to add it before relying on Bangla names in slips.

---

### POST `/api/v1/sales/save-slip/`

Generates the slip PDF (same filters as `seller-printout`) and **stores it on the server** as a `SavedSlip` record. The file is saved under `MEDIA_ROOT/slips/YYYY/MM/`.

**Parameters (query string):**

| Param | Type | Description |
|-------|------|-------------|
| `seller` | int | Seller party ID (required) |
| `date` | `YYYY-MM-DD` | Sale date (required) |
| `shift` | string | Optional shift filter |
| `sale_ids` | string | Optional comma-separated sale IDs |
| `time_from` / `time_to` | `HH:MM` | Optional created-at time window |

```
POST /api/v1/sales/save-slip/?seller=1&date=2026-12-10&shift=সকাল
```

Response `201 Created`:
```json
{
  "id": 4,
  "seller": 1,
  "seller_name": "আব্দুর রহিম",
  "date": "2026-12-10",
  "shift": "সকাল",
  "file_url": "https://<host>/media/slips/2026/12/slip_1_2026-12-10_সকাল.pdf",
  "additional_costs": [
    {
      "source": "organization",
      "id": 1,
      "name": "বাজার ফি",
      "cost_type": "flat",
      "rate": "50.00",
      "shift": null,
      "date": null,
      "batch_sales_count": null,
      "total_cost_amount": null,
      "per_sale_amount": "50.00",
      "sales_count": 1,
      "amount": "50.00"
    }
  ],
  "created_by": 1,
  "created_at": "2026-12-10T14:00:00+06:00"
}
```

> Calling this endpoint repeatedly creates one SavedSlip per call. Deduplicate on the client if needed, or filter by `seller` + `date` + `shift` in the listing endpoint first.

---

### GET `/api/v1/sales/saved-slips/`

Lists stored slips for the current organization.

**Query parameters:**

| Param | Type | Description |
|-------|------|-------------|
| `seller` | int | Filter by seller party ID |
| `date` | `YYYY-MM-DD` | Filter by date |
| `shift` | string | Filter by shift |
| `page` / `page_size` | int | Pagination |

Response `200 OK` — paginated `SavedSlip` objects (same shape as above).

---

### GET `/api/v1/sales/saved-slips/{id}/download/`

Streams the stored PDF file.

Response `200 OK` with `Content-Type: application/pdf` and `Content-Disposition: attachment`.

Error `404` if the slip record or its file no longer exists.

---

## 7. Transactions

A transaction is a financial ledger entry for a party. Sale entries are created automatically when a sale is recorded or cancelled. Payment and adjustment entries are created manually.

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/parties/{id}/transactions/` | all | List all transactions for a party (with running balance) |
| `POST` | `/api/v1/parties/{id}/transactions/` | owner, manager | Record a payment or adjustment |
| `GET` | `/api/v1/parties/{id}/transactions/{id}/` | all | Retrieve a single entry |
| `GET` | `/api/v1/transactions/` | all | List all transactions across all parties |

### Query parameters — `GET /api/v1/parties/{id}/transactions/`

| Param | Type | Description |
|-------|------|-------------|
| `entry_type` | `sale` \| `payment` \| `adjustment` | Filter by entry type |
| `date` | `YYYY-MM-DD` | Filter by exact date |
| `date_from` | `YYYY-MM-DD` | Start of date range |
| `date_to` | `YYYY-MM-DD` | End of date range |
| `shift` | string | Filter sale transactions by exact shift name |
| `page` | int | Page number |

### Transaction object

```json
{
  "id": 1,
  "party": 1,
  "party_name": "আব্দুর রহিম",
  "party_type": "seller",
  "entry_type": "sale",
  "amount": "23750.00",
  "date": "2026-12-10",
  "description": "ইলিশ মাছ — 50.000 kg",
  "reference_note": "",
  "payment_method": "",
  "sale": 3,
  "shift": "সকাল",
  "created_by": 1,
  "created_at": "2026-12-10T10:30:00+06:00",
  "running_balance": "23750.00"
}
```

> `running_balance` is computed per-request in chronological order — it reflects the cumulative balance up to that entry.  
> `sale` is the FK to the sale that generated this entry; `null` for payment/adjustment entries.

**`entry_type` values:**

| Value | Created by | Description |
|-------|------------|-------------|
| `sale` | System (auto) | Recorded when a sale is saved |
| `payment` | Manual (owner/manager) | Cash, bank, bkash, nagad, or other payment |
| `adjustment` | Manual or system | Correction entry; also auto-created on sale cancellation |

**`payment_method` values:** `cash`, `bank`, `bkash`, `nagad`, `other` (blank for `sale` / `adjustment` entries)

---

### POST `/api/v1/parties/{id}/transactions/`

Records a manual payment or adjustment against the party. Balance is updated automatically.

Request:
```json
{
  "entry_type": "payment",
  "amount": "-10000.00",
  "date": "2026-12-10",
  "payment_method": "bkash",
  "reference_note": "TXN-20261210-001",
  "description": "আংশিক পরিশোধ"
}
```

> `entry_type` defaults to `payment` if omitted. `sale` entries cannot be created manually.  
> `date` defaults to today if omitted.  
> Negative `amount` reduces the party's balance (payment clears debt).

Response `201 Created`: Transaction object

---

## 8. Payments

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/payments/` | all | List payments |
| `POST` | `/api/v1/payments/` | owner, manager | Record a payment |

### Query parameters — `GET /api/v1/payments/`

| Param | Type | Description |
|-------|------|-------------|
| `party` | int | Filter by party ID |
| `direction` | `received` \| `paid` | Filter by direction |
| `method` | `cash` \| `bank` \| `bkash` \| `nagad` \| `other` | Filter by payment method |
| `date_from` | `YYYY-MM-DD` | Start date |
| `date_to` | `YYYY-MM-DD` | End date |
| `page` | int | Page number |

### Payment object

```json
{
  "id": 1,
  "party": 2,
  "party_name": "করিম ব্রাদার্স",
  "direction": "received",
  "amount": "10000.00",
  "payment_date": "2026-06-02",
  "method": "bkash",
  "reference_note": "TXN-20260602-001",
  "created_by": 1,
  "created_at": "2026-06-02T14:00:00+06:00"
}
```

**Direction values:**

| Value | Meaning |
|-------|---------|
| `received` | Cash/payment received from buyer |
| `paid` | Payment sent to seller |

### POST `/api/v1/payments/`

Request:
```json
{
  "party": 2,
  "direction": "received",
  "amount": "10000.00",
  "payment_date": "2026-06-02",
  "method": "bkash",
  "reference_note": "TXN-20260602-001"
}
```

Response `201 Created`: Payment object

---

## 9. Billing

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/billing/plans/` | all | List available plans |
| `GET` | `/api/v1/billing/subscription/` | all | Current subscription status |
| `POST` | `/api/v1/billing/checkout/` | all | Initiate a checkout session |
| `POST` | `/api/v1/billing/subscription/cancel/` | all | Schedule cancellation at period end |

All billing endpoints stay reachable even when the organization is locked, so the client can always render the paywall and buy a package.

### GET `/api/v1/billing/plans/`

Response `200 OK`:
```json
{
  "count": 2,
  "results": [
    {
      "id": 1,
      "name": "বেসিক",
      "code": "basic",
      "price": "500.00",
      "currency": "BDT",
      "billing_interval": "monthly",
      "max_users": 3,
      "max_sales_per_month": 500,
      "features": ["parties", "sales", "payments"],
      "is_active": true
    },
    {
      "id": 2,
      "name": "প্রো",
      "code": "pro",
      "price": "1500.00",
      "currency": "BDT",
      "billing_interval": "monthly",
      "max_users": 20,
      "max_sales_per_month": null,
      "features": ["parties", "sales", "payments", "reports", "api"],
      "is_active": true
    }
  ]
}
```

---

### GET `/api/v1/billing/subscription/`

Response `200 OK`:
```json
{
  "id": 1,
  "plan": "pro",
  "plan_name": "প্রো",
  "status": "active",
  "current_period_start": "2026-06-01",
  "current_period_end": "2026-06-30",
  "trial_ends_at": null,
  "cancel_at_period_end": false,
  "locked": false,
  "days_remaining": 30
}
```

`locked` is true whenever the organization must be blocked from all feature endpoints (trial over, expired, cancelled period elapsed). `days_remaining` reports trial days while `trialing` and period days once `active`.

**Status values:**

| Value | Access level |
|-------|-------------|
| `trialing` | Full access until `trial_ends_at`, then hard lock |
| `active` | Full access |
| `past_due` | Full access during grace (paid plans only) |
| `cancelled` | Full access until `current_period_end` |
| `expired` | Locked (HTTP 402) |

---

### POST `/api/v1/billing/subscription/cancel/`

Marks the subscription for cancellation at the end of the paid period. Access continues until `current_period_end`; a new successful payment clears the flag.

Response `200 OK`: subscription object (same shape as `GET /billing/subscription/`, with `cancel_at_period_end: true`).

Error `400` (`no_active_subscription`): no active paid subscription to cancel.

---

### POST `/api/v1/billing/checkout/`

Initiates a gateway checkout session. The gateway is selected by `BILLING_GATEWAY` (default `mock`).

Request:
```json
{ "plan_id": 2 }
```

Response `200 OK`:
```json
{
  "payment_url": "https://api.example.com/api/v1/billing/mock-pay/7f4ee67afbea40f9acdc2b20267000e3/",
  "session_key": "7f4ee67afbea40f9acdc2b20267000e3",
  "tran_id": "TXN-9096B689D9B140F4",
  "amount": "1500.00",
  "currency": "BDT",
  "gateway": "mock"
}
```

With the mock gateway, complete the purchase by calling the returned `payment_url` (see below). When `BILLING_GATEWAY=sslcommerz`, `payment_url` will point at the SSLCommerz hosted page and gateway callbacks arrive at `/api/v1/webhooks/sslcommerz/`.

---

### POST `/api/v1/billing/mock-pay/<session_key>/`

**Mock gateway only.** Simulates the hosted checkout page completing a payment and exercises the real webhook pipeline.

Request:
```json
{ "outcome": "success" }
```

`outcome` is one of `success`, `failed`, `cancelled`.

Response `200 OK`:
```json
{
  "status": "received",
  "payment_status": "succeeded",
  "subscription": { "status": "active", "locked": false, "...": "..." },
  "duplicate_event": false
}
```

On `success` the organization is unlocked immediately for the plan's period; `failed`/`cancelled` only mark the payment record.

---

## 10. Webhooks

| Method | Endpoint | Auth required | Description |
|--------|----------|:---:|-------------|
| `POST` | `/api/v1/webhooks/mock/` | ✗ | Mock gateway completion callback |
| `POST` | `/api/v1/webhooks/sslcommerz/` | ✗ (signature verified) | SSLCommerz IPN callback (future) |

The provider is part of the path (`/api/v1/webhooks/<provider>/`); payloads are processed asynchronously by the same Celery task regardless of provider.

**Throttle:** 60 requests / minute  
**Idempotent:** duplicate `tran_id` / `val_id` values are silently ignored.  
Payload verification happens inside the Celery task (gateway `verify()` — SSLCommerz validation API when that gateway is enabled) before any state change.

Webhook payload (mock provider):
```json
{
  "provider": "mock",
  "tran_id": "TXN-9096B689D9B140F4",
  "status": "SUCCESS",
  "val_id": "MOCKVAL-9F2C1B7D4A0E",
  "amount": "1500.00",
  "currency": "BDT"
}
```

Response `200 OK` immediately (processing is async):
```json
{ "status": "received" }
```

---

## 11. Notifications

Universal in-app notifications: billing/subscription lifecycle messages and
company-wide announcements. Every endpoint below is reachable for any
authenticated member **even when the organization is subscription-locked**.

| Method | Endpoint | Roles | Description |
|--------|----------|-------|-------------|
| `GET` | `/api/v1/notifications/` | all | The current user's notification feed (paginated) |
| `GET` | `/api/v1/notifications/unread-count/` | all | Badge counter |
| `POST` | `/api/v1/notifications/{id}/read/` | all | Mark one notification as read |
| `POST` | `/api/v1/notifications/read-all/` | all | Mark every notification as read |

**List filters:** `is_read=true|false`, `kind=subscription|billing|announcement|system`,
`code=<notification code>`, pagination params.

Login and register responses carry `"unread_notifications": <count>` so the app
can render its badge immediately.

### Notification object

```json
{
  "id": 4,
  "kind": "subscription",
  "code": "subscription_locked",
  "title": "সাবস্ক্রিপশন মেয়াদোত্তীর্ণ",
  "body": "আপনার ট্রায়াল/প্যাকেজের মেয়াদ শেষ। ব্যবহার চালিয়ে যেতে একটি প্যাকেজ কিনুন।",
  "severity": "critical",
  "action_url": "/billing/plans/",
  "data": {},
  "organization": 1,
  "is_read": false,
  "read_at": null,
  "created_at": "2026-12-20T13:12:17+06:00"
}
```

**Emitted codes (backend-driven):**

| `code` | `kind` | Trigger |
|---|---|---|
| `welcome_trial` | subscription | registration — trial started |
| `trial_ending` | subscription | daily task when ≤3 trial days remain |
| `subscription_locked` | subscription | trial/plan expiry locked the org |
| `renewal_due` | subscription | daily task when ≤3 period days remain |
| `cancellation_scheduled` | subscription | cancel endpoint accepted |
| `payment_succeeded` | billing | gateway payment unlocked/renewed the org |
| `payment_failed` | billing | gateway payment failed or was cancelled |
| `announcement` | announcement | company announcement broadcast (Django admin ▸ Notifications ▸ Announcements) |

Company announcements are authored and broadcast from Django admin (an admin
action broadcasts immediately; published-but-unsent announcements are picked up
by a daily Celery sweep). Read notifications older than 90 days are pruned by a
nightly task.

---

## 12. Schema & Docs

| Endpoint | Description |
|----------|-------------|
| `GET /api/schema/` | OpenAPI 3.1 JSON schema |
| `GET /api/docs/` | Swagger UI (interactive) |
| `GET /admin/` | Django admin panel |

---

## HTTP Status Codes

| Code | Meaning |
|------|---------|
| `200` | OK |
| `201` | Created |
| `204` | No Content (logout) |
| `400` | Validation error |
| `401` | Not authenticated |
| `403` | Forbidden (wrong role or tenant) |
| `402` | Subscription required / plan limit exceeded |
| `404` | Not found |
| `429` | Rate limit exceeded |
| `500` | Internal server error |

---

## Roles Summary

| Role | Parties | Products | Config | Sales | Payments | Billing |
|------|:---:|:---:|:---:|:---:|:---:|:---:|
| `owner` | R/W | R/W | R/W | R/W | R/W | R/W |
| `manager` | R/W | R/W | R | R/W | R/W | R/W |
| `staff` | R | R | — | Create + own R | — | R/W |

> R = read, W = write, — = no access

---

## Subscription Access Matrix

| Endpoint type | `active` / `trialing` | `past_due` (grace) | `cancelled` / `expired` |
|---|:---:|:---:|:---:|
| Read (GET) | ✓ | ✓ | ✗ |
| Write (POST/PATCH) | ✓ | ✓ | ✗ |
| Write after grace period | ✓ | ✗ | ✗ |

Grace period default: **7 days** after `current_period_end` (configurable via `SUBSCRIPTION_GRACE_PERIOD_DAYS` env var). Trials do **not** get a grace period — access ends the moment `trial_ends_at` passes. Auth and billing endpoints are always reachable regardless of subscription state; every blocked feature endpoint returns HTTP **402** with error code `subscription_required`.
