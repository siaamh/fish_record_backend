# App Update: Party Sorting & Filters (Date, Shift, Party)

Short guide for the latest backend update on the **Parties** page. The app is already built — only apply these updates.

---

## 1. Filter by Date, Shift & Party

`GET /api/v1/parties/` now supports combining all of these optional filters:

| Param | Example | What it does |
|---|---|---|
| `date` | `?date=2026-12-10` | Shows only parties with active sales on that exact date |
| `date_from` / `date_to` | `?date_from=2026-12-01&date_to=2026-12-31` | Shows only parties with active sales in that date range |
| `shift` | `?shift=সকাল` | Shows only parties with active sales in that exact shift |
| `party` | `?party=1` or `?party=1,2` | Filter to specific party ID(s) |
| `type` | `?type=seller` or `buyer` | Filter by seller/buyer (existing) |
| `search` | `?search=rahim` | Search by name or phone (existing) |

When `date`, `date_from`, `date_to`, or `shift` are passed, `total_shifts` and `shifts` on each party are calculated for that filtered range too.

The same `date`, `date_from`, `date_to`, `shift` filters also work on:
- `GET /api/v1/parties/{id}/` (`shift_summary`)
- `GET /api/v1/parties/{id}/ledger/`
- `GET /api/v1/parties/{id}/transactions/`
- `GET /api/v1/sales/` (also supports `?party={id}` to match either seller or buyer)

---

## 2. Sort Parties Based on Shift

Pass `ordering` to `GET /api/v1/parties/?ordering=...`:

| Value | Sort order |
|---|---|
| `total_shifts` | Fewest shifts first (0, 1, 2…) |
| `-total_shifts` | Most shifts first (highest first) |
| `shift` | Shift name A → Z (parties with no shift appear last) |
| `-shift` | Shift name Z → A (parties with no shift appear last) |
| `name` / `-name` | Party name A → Z / Z → A |
| `credit` / `-credit` | Credit balance low → high / high → low |
| `debit` / `-debit` | Debit balance low → high / high → low |
| `created_at` / `-created_at` | Oldest / newest first |

Sorting happens across all matching records **before** pagination, so every page is in the exact right order.

---

## 3. Shift Dropdown Options

`GET /api/v1/parties/shifts/` returns all distinct shift names for your dropdown:

```json
{
  "shifts": ["বিকাল", "সকাল"]
}
```

Optional query params: `date`, `date_from`, `date_to`, `type` (`seller` | `buyer`).

---

## 4. Party Shift Count & Clickable Accounts

Each party returned by `GET /api/v1/parties/` and `GET /api/v1/parties/{id}/` includes:

```json
{
  "id": 1,
  "type": "seller",
  "name": "আব্দুর রহিম",
  "credit": "1500.00",
  "debit": "0.00",
  "total_shifts": 3,
  "shifts": ["বিকাল", "সকাল"]
}
```

- `total_shifts`: number of distinct `(date + shift)` sessions (cancelled sales and blank shifts excluded).
- `shifts`: sorted list of shift names for that party.

---

## What to Change in the App

1. **Add Filter Bar** on the Parties page with **Date** (single date or range), **Shift** (dropdown loaded from `GET /api/v1/parties/shifts/` + `"All"`), and **Party** (selector/search). Pass them as query params to `GET /api/v1/parties/`.
2. **Add Sort Control** on the Parties page with options:
   - Most Shifts (`-total_shifts`)
   - Fewest Shifts (`total_shifts`)
   - Shift A–Z (`shift`)
   - Shift Z–A (`-shift`)
   - Name (`name` / `-name`)
3. **Show `total_shifts` and `shifts`** on each party row/card.
4. **Make Each Party Account Clickable** — tapping opens the party detail screen using:
   - `GET /api/v1/parties/{id}/`
   - `GET /api/v1/parties/{id}/ledger/`
   - `GET /api/v1/parties/{id}/transactions/`
   - `GET /api/v1/sales/?party={id}`
   - Pass the active `date` / `date_from` / `date_to` / `shift` filters through if selected.
5. **Refresh** the list and opened detail page after creating, editing, or cancelling a sale.
