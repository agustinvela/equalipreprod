# Equali - Technical Documentation & User Guide

## Overview
Equali is a Streamlit-based treasury and invoice management tool for Barbuss. It connects to PostgreSQL and uses Microsoft Entra ID for SSO.

## Tech Stack
- **Frontend/Backend:** Streamlit (Python, single file ~4,900 lines)
- **Database:** PostgreSQL with psycopg2 connection pool (2-25 connections)
- **Auth:** Microsoft Entra ID via `st.login("microsoft")`, restricted to `@barbuss.com`
- **Email:** Microsoft Graph API (OAuth2 client credentials)
- **Secrets:** Streamlit Secrets + `.env` file

## Architecture
```
User -> Streamlit Cloud -> Microsoft Entra ID (SSO)
              |
              v
      PostgreSQL Database
```

## Database Tables
| Table | Purpose |
|-------|---------|
| `invoice_requests` / `invoice_attachments` | Global (UK/SA) |
| `scl_invoice_requests` / `scl_invoice_attachments` | SCL (Chile) |
| `anr_invoice_requests` / `anr_invoice_attachments` | AND (Argentina) |
| `df_invoice_requests` / `df_invoice_attachments` | DF |
| `ba_invoice_requests` / `ba_invoice_attachments` | BA |
| `liq_invoice_requests` / `liq_invoice_attachments` | LIQUIDADORES |
| `incoming_transfers` | Pending bank transfers |
| `recovery_transfers` / `recovery_payment_debits` | Recovery payments |
| `audit_logs` | Field-level change history |
| `user_permissions` | Email -> role mapping |

Attachments stored as BYTEA (binary) with auto-incremented `attachment_number` per request.

## Roles
- **ADMIN:** Full edit access, delete records, audit logs, user management, Payments Tracker
- **USER:** Submit requests, edit own comments/allowed fields, download/upload attachments

## Core Modules (Tabs)

### Tab 1: Incoming Transfers
View pending bank transfers with aging (days since received). Non-admins can edit `barbuss_reference`, `comments`, `factura`, `concepto`, `concepto_2`. Admins can edit all fields. Edits auto-save. `concepto` options: Oponente, Recupero, Liability, Gastos, Capital, CCO.

### Tab 2: Invoice Requests
Six sub-tabs: **Global, SCL, AND, DF, BA, LIQUIDADORES**. Each has:
- **Manual form** - Fill fields, submit, receive confirmation email
- **Bulk upload** - Excel template download + upload
- **Search & history** - Data editor with inline editing and status indicators

**Status indicators:** `⚪ Pending` (no invoice), `🟢 Invoiced` (invoice present), `🔴 CN Done` (credit note present).

### Data Editor Behavior
- `@st.fragment` decorator for performance
- Non-admins: edit `comments` only (plus allowed transfer fields in Tab 1)
- Admins: edit most fields except `id`, `request_user`, `created_at`, `Status`
- Auto-commits to DB with toast notification
- Email sent when `factura` or `nota_de_credito` is set for the first time
- All changes logged to `audit_logs`

### Attachments
- **Download:** Check "Select" boxes, click download button, get ZIP grouped by reference
- **Upload:** Check "Select" boxes, pick files, click upload. Files inserted with auto-numbering.

### Tab 3: Recovery Transfers
View recovery payment data with debit matching.

### Tab 4: History
View historical incoming transfers (processed).

### Tab 5: Admin & Audit Logs (ADMIN only)
- **User Role Management:** Add/edit `USER`/`ADMIN` roles
- **Audit Trail:** Filter by user/table/record ID, last 1000 entries, 24h change metric

### Tab 6: Payments Tracker (ADMIN only)
- Recovery payment data with debit matching
- Auto-matches debits by `barbuss_reference` prefix
- Supports manual debit entry and Excel upload

## Email Notifications
| Trigger | Recipient |
|---------|-----------|
| Invoice request submitted | Submitter (confirmation with details) |
| `factura` set first time | Submitter (invoice ready) |
| `nota_de_credito` set first time | Submitter (credit note ready) |
| SCL request submitted | karen.rivera@barbuss.com |

## How to Use

### Login
1. Open the app URL
2. Click **"Log in with Microsoft"**
3. Sign in with your `@barbuss.com` account

### Submit Invoice Request (Manual)
1. Go to **Tab 2**
2. Select your form (Global/SCL/AND/DF/BA/LIQUIDADORES)
3. Fill required fields, click **Submit**
4. Check your email for confirmation

### Bulk Upload
1. Click **"Download Template"** in your form tab
2. Fill the Excel file
3. Upload via the file uploader
4. Review success/error messages

### Edit Existing Requests
1. Search in the history section
2. Click editable cells (depends on role)
3. Changes save automatically

### Add Attachments
1. Check **Select** boxes on target rows
2. Pick files in the upload section
3. Click **Upload to Selected Rows**

### Download Attachments
1. Check **Select** boxes on rows
2. Click **Download Attachments for Selected Rows**
3. Click **Download ZIP** to save

## Odoo Integration

### Overview
Equali pushes draft invoices to Odoo 17 Cloud via JSON-RPC and syncs payment statuses back. The integration is **optional** — if Odoo credentials are not configured, the app works normally without it.

### Architecture
```
Invoice Submitted ──> push_invoice_to_odoo() ──> Odoo JSON-RPC (account.move create)
                                                       │
Admin "Sync" button  <── sync_odoo_payment_status() <──┘  (reads payment_state)
```

### Configuration
Credentials are resolved in order:
1. **Streamlit Secrets** — `.streamlit/secrets.toml` under `[odoo]`
2. **Environment variables** — `ODOO_URL`, `ODOO_DB`, `ODOO_USERNAME`, `ODOO_API_KEY`

See `.env.sample` for the required variables.

### Database Columns (auto-migrated)
Every invoice table (`invoice_requests`, `scl_invoice_requests`, `anr_invoice_requests`, `df_invoice_requests`, `ba_invoice_requests`, `liq_invoice_requests`) gets two columns added at startup via `ensure_odoo_columns()`:
- `odoo_move_id INTEGER` — Odoo `account.move` ID
- `odoo_payment_state VARCHAR(50)` — last synced payment state (`not_paid`, `in_payment`, `paid`, etc.)

### Push Flow (per form submission)
After the local DB commit and email notification, each regional form calls:
```python
odoo_move_id = push_invoice_to_odoo(region, request_data, new_id)
if odoo_move_id:
    cur.execute("UPDATE <table> SET odoo_move_id = %s WHERE id = %s", (odoo_move_id, new_id))
    conn.commit()
```

### Sync-Back (Admin UI)
In **Tab 5 → Odoo Sync**, admins can:
- Select a region (or ALL) and click **Sync Payment Status from Odoo**
- View all Odoo-linked invoices in the collapsible overview

`sync_odoo_payment_status()` reads `payment_state` and `name` from Odoo and updates `odoo_payment_state` and `factura` columns locally.

### Entity Mapping
`ODOO_ENTITY_MAP` (near line 529) maps each region to Odoo IDs (`partner_id`, `product_id`, `journal_id`, `account_id`). These must be filled in with real Odoo record IDs before the push will create invoices.

### Key Classes & Functions
| Symbol | Purpose |
|--------|---------|
| `_OdooClient` | Minimal JSON-RPC client (authenticate, execute_kw, create/read invoice, get currency) |
| `get_odoo_client()` | Returns configured client or `None` |
| `push_invoice_to_odoo(region, data, local_id)` | Creates draft `account.move` in Odoo, returns move ID |
| `sync_odoo_payment_status(table, id_col)` | Bulk-reads payment state from Odoo, updates local DB |
| `ensure_odoo_columns()` | Idempotent DDL migration run at startup |

## Dev Mode
Set `DEV_MODE=true` to bypass Microsoft auth. Set `DEV_USER_EMAIL` for fake identity.

## Key Files
- `Equali.py` - Main application
- `.env` / `.env.sample` - Local environment variables
- `requirements.txt` - Python dependencies
- `.streamlit/secrets.toml` - Production secrets (Streamlit Cloud)
