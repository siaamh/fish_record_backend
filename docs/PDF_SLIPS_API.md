# Fish Record — Slip PDF Generation & Storage API

Focused reference for the seller-slip PDF features only. Auth for every endpoint:
`Authorization: Bearer <access_token>`. Base URL: `/api/v1/`.

Four endpoints, one shared generation pipeline:

| # | Method | Endpoint | Purpose |
|---|--------|----------|---------|
| 1 | GET | `/sales/seller-printout-pdf/` | Generate PDF, stream it to the client (nothing stored) |
| 2 | POST | `/sales/save-slip/` | Generate the same PDF, store it server-side, return a `SavedSlip` record |
| 3 | GET | `/sales/saved-slips/` | List stored slips (paginated, filterable) |
| 4 | GET | `/sales/saved-slips/{id}/download/` | Download a previously stored slip's file |

---

## 1. Shared parameters

Endpoints 1 and 2 take identical query parameters. The sales batch they cover is
"all non-cancelled sales of this seller on this date", narrowed by the optional
filters. The same filtering logic backs the JSON printout
(`GET /sales/seller-printout/`), so results always match between JSON and PDF.

| Param | Required | Type | Description |
|-------|:---:|------|-------------|
| `seller` | ✓ | int | Seller party ID |
| `date` | ✓ | `YYYY-MM-DD` | Sale date |
| `shift` | ✗ | string | Free-text shift; restricts batch to that shift |
| `sale_ids` | ✗ | string | Comma-separated sale IDs, e.g. `sale_ids=11,12,13` — print exactly these sales |
| `time_from` | ✗ | `HH:MM` | Restrict batch by `created_at` time window |
| `time_to` | ✗ | `HH:MM` | Used together with `time_from` |

Error responses (both endpoints):

- `400` `missing_params` — `seller` or `date` absent; offending fields listed in `error.fields`
- `404` `not_found` — seller doesn't exist in your organization (or wrong type)

## 2. GET `/sales/seller-printout-pdf/` — generate and stream

```
GET /api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10&shift=সকাল
GET /api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10&sale_ids=11,12,13
GET /api/v1/sales/seller-printout-pdf/?seller=1&date=2026-12-10&time_from=06:00&time_to=12:00
```

**Response `200`** — binary PDF:

- `Content-Type: application/pdf`
- `Content-Disposition: attachment; filename="slip_<seller>_<date>[_<shift>].pdf"`
- Body: PDF bytes (starts with `%PDF-`)

No server-side state is created. Ideal for "print now / share now" flows.

### Client snippet (fetch + blob download)

```javascript
async function downloadSlip(baseUrl, token, params) {
  const qs = new URLSearchParams(params).toString();
  const res = await fetch(`${baseUrl}/sales/seller-printout-pdf/?${qs}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => null);
    throw new Error(err?.error?.message ?? `HTTP ${res.status}`);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  // open print/share dialog, or trigger a file save:
  const a = document.createElement('a');
  a.href = url;
  a.download = `slip_${params.seller}_${params.date}.pdf`;
  a.click();
  URL.revokeObjectURL(url);
}
```

## 3. POST `/sales/save-slip/` — generate and store

```
POST /api/v1/sales/save-slip/?seller=1&date=2026-12-10&shift=সকাল
```

Generates the identical PDF, writes it to the server under
`MEDIA_ROOT/slips/YYYY/MM/`, and creates a `SavedSlip` database record scoped to
your organization.

**Response `201 Created`:**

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

> `file_url` is provided for reference. For reliable authenticated retrieval
> prefer the download endpoint (§5), which also enforces tenant scoping.

Behaviour notes:

- Each call creates a **new** `SavedSlip` row — the endpoint does not dedupe.
  Before saving, the client can check `GET /sales/saved-slips/?seller=&date=&shift=`
  to avoid duplicates.
- `commission_override`, shift costs, and org-level additional costs are all
  reflected in the generated totals at generation time. Regenerate (and save
  again) after commission overrides or cost changes if a stored copy must stay
  accurate.

## 4. GET `/sales/saved-slips/` — list stored slips

**Query parameters:** `seller` (id), `date` (`YYYY-MM-DD`), `shift` (string),
plus standard pagination (`page`, `page_size` — default 25, max 100).

**Response `200`** — paginated `SavedSlip` objects (same shape as the save-slip
response body above) under the usual envelope:

```json
{
  "count": 12,
  "next": "https://<host>/api/v1/sales/saved-slips/?page=2",
  "previous": null,
  "results": [ { "id": 4, "seller": 1, "seller_name": "আব্দুর রহিম", "date": "2026-12-10", "shift": "সকাল", "file_url": "...", "created_by": 1, "created_at": "..." } ]
}
```

Only slips belonging to the caller's organization are returned.

## 5. GET `/sales/saved-slips/{id}/download/` — download a stored slip

```
GET /api/v1/sales/saved-slips/4/download/
```

**Response `200`** — binary PDF stream with `Content-Type: application/pdf` and
`Content-Disposition: attachment; filename="<stored filename>"`.

Errors:

- `404` `not_found` — no `SavedSlip` with that id in your organization
- `404` `file_missing` — record exists but the underlying file is gone (e.g.
  storage reset; see §7)

## 6. What the PDF contains

A5 portrait slip:

1. Header — organization name, "Seller Slip" subtitle, rule line
2. Seller info block — name, phone, date, shift (when a shift filter was used)
3. Sales table — row per sale: `#`, Buyer, Product, Qty (kg), Price/kg, Total,
   Net — with banded rows and a repeating header if it spills to page 2
4. Totals block — Total Quantity, Gross Total, Commission, Additional Costs,
   and **Net to Seller** highlighted on a filled row
5. Additional Costs Details table — itemized breakdown of each org-level and
   shift-level cost applied to the slip (shown when costs are present)
6. Footer rule and "Generated by Fish Record"

Money and quantity values come straight from the sales' computed fields, so they
always match the JSON printout totals.

## 7. Known limitations & operational notes

| Item | Detail | Mitigation |
|---|---|---|
| Bangla text in PDF | Built-in Helvetica fonts cannot render Bangla glyphs; Bangla names appear blank/garbled in PDFs (JSON endpoints are unaffected) | Backend to embed a Unicode font (e.g. Noto Sans Bengali) when Bangla slips are required — requested separately |
| File persistence | Files live on local disk under `MEDIA_ROOT`; on platforms that reset the filesystem between deploys (e.g. Render without a persistent disk), stored files vanish while `SavedSlip` rows remain → `404 file_missing` | Attach a persistent disk or move to S3-backed storage (django-storages); until then treat streaming download (§2) as the primary path and saving as best-effort |
| Duplicate saves | `save-slip` creates one record per call | Client-side dedupe via the list endpoint filters |

## 8. Suggested app flow

1. **Print/share now:** call the JSON printout to preview totals, then hit
   `seller-printout-pdf` with the same params and hand the blob to the OS
   print/share sheet.
2. **Archive:** call `save-slip` (optionally after checking for an existing
   record via `saved-slips` filters); keep the returned `id`.
3. **Re-open later:** list `saved-slips` per seller/date; download via
   `saved-slips/{id}/download/`.
4. **After any commission override / shift-cost change:** regenerate — old saved
   copies keep the old numbers by design (a stored slip is a snapshot).
