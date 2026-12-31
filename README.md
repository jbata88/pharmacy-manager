# Pharmacy Manager

Offline pharmacy management for a single Windows laptop: sales, purchases, stock by batch and expiry date, and user logins. All data lives in one local SQLite file; no internet connection is needed.

Status: **phase 1 (core)**. Returns, stock counts, reports, Falcon (Oracle) migration and recommendations follow in later phases. See the design proposal for the full plan.

## What works now

- **Sign-in** with two roles. *Admin*: everything, including product prices, users, opening stock and voiding sales. *User*: sales, purchases, stock views, suppliers. First sign-in is `admin` / `admin`, and the app forces a new password.
- **Products** with trade and scientific name, several barcodes, and pack sizes (for example strip = 1, box = 3) each with its own tax-inclusive shelf price and tax rate.
- **Purchases**: supplier invoices with batch number, expiry date, quantity, free bonus quantity and cost. Bonus goods lower the recorded cost. Expired goods are refused; goods expiring within 180 days get a warning. The shelf price can be updated from the invoice.
- **Sales (POS)**: scan or search, choose box or strip, discounts, cash/card/on account. Stock is always taken from the batch that expires first, and expired stock is never sold. Out-of-stock items suggest alternatives with the same scientific name. Only an admin can change a price at the till. `F2` opens a new sale, `F9` completes it.
- **Falcon-style screens**: Sales, Purchase, Return Sales, Return Purchase and IN/OUT Voucher use Falcon's layout: number and date on top, payment method and customer/dealer fields, "Work with Items By Trade Name / Generic Name", a grid with a yellow entry row (type or scan the Item Code, or type the Item Name), then Remark, Discount, Tax, TOTAL and NET TOTAL with Save. Enter moves to the next box in the line and, after the last one, back to Item Code. A barcode scanned into a Qty box by mistake is added as a new item. Expiry dates are typed day/month/year (052028 = May 2028). The Sales screen also has Amount Paid, change, and the previous receipt's total/paid/change.
- **Orders preparation** (/order-prep, GET /api/inquiry/order-prep?supplier_id=): all items of a dealer (item card dealer, purchases, batches, Falcon history) with stock, nearest expiry, expired, order level, 30-day sales and cost per box; type Order Qty per item (kept per dealer in the draft store), order list below with Excel export, print and clear.
- **Sortable lists**: click a column title in any list or report table to sort (again = reverse, arrow shows the column); frontend/src/components/sortTables.ts reorders rows in the page and re-applies after redraws; typing grids (tr.entry/tr.line) and statement tables (tr.f-*) are skipped, add class no-sort to opt out. Dates/times show as dd/mm/yyyy HH:MM (fmtTime).
- **QR code + barcode**: an item can have normal barcodes / item codes and a QR code (Barcode.kind = barcode | qr; QR Code box on the item card and on the Purchase new-item form). Each code's GTIN is stored (app/gs1.py: EAN-8/12/13, GTIN-14, or GS1 QR/DataMatrix with 01 = GTIN, 17 = expiry, 10 = batch, 21 = serial), so a QR scan of any pack finds the item by its GTIN even when only the barcode is saved. On Purchase a scanned QR fills expiry and batch. /api/products/code/{code} accepts codes with slashes.
- **Returns and vouchers**: Return Sales only accepts items that were really sold: its search (item name, code, barcode or receipt #12) lists sold items only, one row per sale with the date and time, quantity sold, already returned, price paid and cashier (GET /api/docs/returnable). Each returned line points to its sale line; the quantity cannot exceed sold minus returned, the refund is the price paid, the stock goes back to the batch it was sold from, and a sale with returns cannot be voided. Falcon sales from before go-live are not returnable (use an IN voucher). It records the refund (cash refunds lower the expected cash in Close day). Return Purchase sends stock back to a dealer from the expiry date you pick (expired stock included). IN/OUT vouchers move stock in from or out to another pharmacy. Each has its own numbering. Any user can enter them; a closed day blocks them.
- **Items** (Falcon's Add Item, Change Item Information, Delete Item and Change Items Sales Price): dealer, item code and alternate codes, cost and sale price, order level, location, tax, expiry days warning, unit and unit size, generic name, manufacturer, category, classification, dosage, precautions, interactions and remarks. Delete removes an item that was never used, hides one with history, and refuses one with stock. The price grid lists stock, latest cost and nearest expiry with editable retail prices.
- **Falcon inquiry screens**: Tally Amounts (count the drawer and hand it to another user, who confirms with their password; shows that user's expected cash, card and on-account takings since their last hand-over; Daily Close opens Close day with the cash filled in), Daily Transactions Report (every voucher type, by date, number or user, with item and account detail), Sales Profit List (initial stock, purchases, returns, net sales, cost, vouchers, last inventory, profit), Sales Cost (per item, sales and returns, export to Excel), Detail Daily Inquiry (per user or all), Suggested Order Items (per dealer: available, sold, this year, last year including Falcon history, monthly average, suggested order) and Item Inquiry (details, stock by expiry, alternatives).
- **Price range search**: the Items list and Item Inquiry find items whose box or strip retail price is between two amounts.
- **Stock & expiry**: expired and soon-to-expire batches (30 to 365 days), all batches with cost value, and a reorder list. Admins can enter opening stock.
- **Sales history** by day with batch detail; admins can void a sale, which returns stock to the same batches. Admins can also press "change" next to the payment to correct it (cash / credit card / on account; POST /api/sales/{id}/payment): totals and reports follow, the sale shows who changed it and when (audit log), a closed day must be reopened first, and a shift hand-over already confirmed keeps its figures.
- **Close day**: end-of-day totals (cash, credit card, on account, tax, profit, voids, purchases), opening and counted cash with the over/short difference. Once a day is closed, no sales, purchases, voids or stock entries can be made for it; only an admin can reopen it. Past days with sales that were never closed are flagged on the dashboard. Any user can close a day.
- **Audit log** of price changes, user changes, opening stock, voids, and closing/reopening days.
- **Close year** (admin): the year's sales (cash, card, on account), discounts, voids, tax, gross profit and purchases, a month-by-month table, and stock value at cost on 31 December with the expired part. A year can be closed once 31 December is closed and every day with sales in that year is closed. An admin can also choose to close the current year early, any day before 31 December, once today is closed: the figures and the lock then run up to that day, later days stay open for work, and the year can be closed again after 31 December to include them. Closing saves the figures, keeps a year-end backup outside the 30-day rotation, and locks the year (no sales, voids, back-dated invoices or day reopening). Stock carries over. An admin can reopen a year.
- **Import drug list** (admin, Products page): load the Jordan drug list that comes with the app (about 10,800 JFDA-registered products and packs, ~7,500 with a public price and ~5,200 with a barcode), or any Excel/CSV list such as a Falcon export. Columns are recognised in English or Arabic and can be changed by hand; a preview shows what will happen first. Imported products get no stock. Existing products (same barcode, or same trade name + strength + form) are never overwritten; only their empty fields are filled, and their prices change only if you tick that box. A backup is saved before each import.
- **Backup & restore** (admin): download a backup file at any time; automatic backups every night at 00:00 (laptop time) and at Close day, last 30 kept; a midnight missed because the laptop was off or asleep or the app was closed is made as soon as the app runs again. The Backup page shows the last good backup and the next one, and admins see a red banner if a backup failed or none was made for over a day. Backups are optionally copied to a second folder such as a USB drive or OneDrive; restore from a backup file (the current data is saved as a safety copy first).

## Arabic screens (العربية)
- **Menu:** the menu shows categories (Transactions, Items & stock, Daily & reports, Admin); click one to drop down its screens. **F2 saves** on every screen with a Save button (Sales, Purchase, returns, vouchers, Tally, item screens, dealers).
- **Item Code cell:** type a barcode or a short code (for example V, as in Falcon) and press Enter or Tab: the item comes straight in. An exact code wins (V and v can be different items), otherwise capitals do not matter; if several items share the code a pick list opens; if no item has it, the text is searched as a name.
- **Moving in the grid:** on Sales, Purchase, returns and vouchers the arrow keys move between boxes (Up/Down to the line above/below, Left/Right to the next box once the cursor is at the end of the text); Tab, Shift+Tab and clicking also work, so any line can be changed before saving.
- **Stock & expiry search:** type part of an item name to see only its batches.
- **F3 on Sales: split boxes into strips.** Type the boxes to open, strips per box and (optionally) the strip price. A box-only item gets a Strip unit; from then on its stock and history are counted in strips (box = N strips). Recorded in the stock history.
- **Unsaved entries stay:** lines typed on Sales, Purchase, returns or vouchers stay on that screen when you open another screen, reload, or sign in again on this laptop (kept per user). Stock and prices are fetched again when you come back, and saving empties the screen.
- The **English / العربية** switch is at the bottom of the menu and on the sign-in screen. The choice is kept on this laptop.
- In Arabic every screen, report, report note and message is shown in Arabic and laid out right to left. Item names, generic names, dealer names and other typed data stay exactly as entered. Numbers stay in Western digits.
- How it works: screens are written in English; `frontend/src/i18n/index.ts` translates the text on the page from `frontend/src/i18n/ar.ts` (exact phrases first, then known message patterns from the server). To fix or add a translation, edit `ar.ts` and rebuild.

## Run on Windows

1. Install Python 3.11 or newer from python.org and tick **Add python.exe to PATH**.
2. Copy this folder to the laptop and double-click `run.bat`. The first time, a window shows the setup progress for a minute and a **Pharmacy Manager** shortcut is added to your desktop.
3. From then on, double-click the desktop shortcut (or `run.bat`). The app starts in the background with no black window and opens in your browser at http://127.0.0.1:8000. Opening it again while it is running just opens the browser.
4. To stop it, use **Shut down app** at the bottom of the menu (close the day first). `stop.bat` also stops it if the browser is closed.

A small "Starting" window with a progress bar shows while the app starts. Data is stored in `%LOCALAPPDATA%\PharmacyManager\pharmacy.db`, with backups in the `backups` folder next to it. If the app does not open, send `launcher.log` from that folder. Copy that folder to a USB drive or cloud folder regularly.

## Trial import from Falcon

Falcon's Oracle backup (`BACKUP_*.dmp`, made with Oracle's classic `exp` tool) is read directly; no Oracle software is needed.

1. Put the backup (`.dmp`, or the `.zip` holding it) in this folder. Never commit it: it is ignored by git.
2. Double-click `import_falcon.bat`. It builds a separate trial copy in `%LOCALAPPDATA%\PharmacyManager\FalconTrial` (starting from empty each time) and opens a check sheet in Excel.
3. Double-click `run_trial.bat` to open the trial copy at http://127.0.0.1:8001 (first sign-in admin / admin). `stop_trial.bat` stops it. The everyday app and its data are not touched.

**Go-live** (switch-over day): shut the app down, then double-click `golive_falcon.bat`. It loads the newest Falcon backup into the everyday database after saving a full copy of it (`backups\before-falcon-go-live-*.db`). Practice data is cleared, user accounts and settings are kept. Opening stock is dated the day after the backup's last invoice (e.g. 1 Jan 2027 00:00), so it belongs to the new year. It refuses to run again once sales or purchases have been made.

What is copied: items with all their barcodes, shelf prices and tax rates; stock on hand split by expiry date; suppliers (Arabic names kept); every sales, purchase, return and stock voucher line of every year in the backup, as read-only history. Not copied: Falcon user passwords, insurance plans, patients, cheques and accounts.

The check sheet compares Falcon's totals with the import (stock boxes and value, yearly sales and purchase totals) and lists items to look at (stock without an expiry in Falcon's stock-by-expiry list, part boxes, negative stock, prices that look wrong, shared barcodes).

## Design notes

- Money is stored as whole fils (1 JOD = 1000 fils). Shelf prices include tax; the tax part of each sale line is worked out from the product's rate.
- Stock is stored in each product's smallest unit. It never changes without a row in `stock_movements`; `batches.qty_on_hand` is a running total kept in the same transaction.
- `products.legacy_id` is reserved for the Falcon migration; `products.source` says where an imported product came from (`jordan-list`, `falcon`, ...).
- The Jordan list (`backend/app/data/jordan-drug-catalog.xlsx`) is built by `tools/build_jordan_catalog.py` from [izzatahmed/dalil](https://github.com/izzatahmed/dalil), which collects JFDA data: the registered-medicines workbook (June 2026) plus the JFDA public price search (Nov 2026). Price priority: JFDA search 2026-11, Drug Center website 2026-11 (retail, unofficial), JFDA reduced list 2023-07, JFDA price list 2020-12. The file's "Price Source" and "Price Date" columns say which one each price came from. Rebuild with `python tools/build_jordan_catalog.py <dalil checkout> backend/app/data/jordan-drug-catalog.xlsx`.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/pytest            # backend tests
../.venv/bin/uvicorn app.main:app --reload   # API on :8000

cd frontend && npm install && npm run dev    # UI on :5173, proxies /api to :8000
npm run build                                # writes the UI into backend/app/static
```

The built UI in `backend/app/static` is committed so the laptop only needs Python.

Settings (environment variables): `PHARMACY_DATA_DIR`, `PHARMACY_DB_URL`, `PHARMACY_BACKUP_DIR`, `PHARMACY_SESSION_HOURS` (default 12), `PHARMACY_NEAR_EXPIRY_DAYS` (default 90), `PHARMACY_ADMIN_PASSWORD` (first run only).
