# Design

**Goal:** two agents interact to make a website, and anyone can use it by adding an API key.

## How a store is built

```
 brief ──> CODER (AI model) ──> store.json draft
              ^                      │
              │ gaps + advice        v
          REVIEWER (AI) <── VERIFIER (plain code)
                             1. check the content
                             2. build the real shop and dashboard
                             3. sign in, place orders, void them, retry them
                                     │ all green
                                     v
                         store.json + certificate ──> web/ ──> running site
```

1. The person gives a brief to `start.py`.
2. The Coder returns one JSON object: brand, colours, copy, 8 products, one drawing per product.
3. The Verifier returns **gaps**: `{check, severity, issue}`. Severity is `blocker` or `major`; any gap blocks.
4. The Reviewer turns gaps into advice. It cannot change the verdict.
5. This repeats for at most 5 rounds, within token and time limits. It also stops on a repeated draft or the same gaps three times. See the README for the limits.
6. On approval the store is installed. If it is never approved, the current store is left alone.

**The one rule:** the builder cannot approve its own work. Only code can pass a release.

`runs/<time>/report.json` keeps the conversation, each round's gaps, tokens, cost estimate and the certificate (a SHA-256 of the approved `store.json`).

## What the Verifier checks

| Stage | Checks |
|---|---|
| Content (`agent/gate.py`) | Lengths, plain text only, prices, stock, unique ids, colour contrast, drawings limited to safe shapes |
| Shop (`shop_server/ui_audit.py`) | 26 checks: page structure, accessibility, bag, wishlist, live stock, checkout |
| Dashboard (`shop_server/admin_audit.py`) | 12 checks: sign-in, stock, invoices, totals, simultaneous orders, repeated orders |
| Live orders (`shop_server/live_tests.py`) | 8 end-to-end tests over HTTP |

Not checked: whether the design looks good, or whether the copy is true and fits the brief. A person should read it.

## Server

Python standard library: `ThreadingHTTPServer` and SQLite.

| Route | Access | Purpose |
|---|---|---|
| `/` | public | Shop |
| `/products.js`, `/api/products` | public | Catalogue and live stock from the database |
| `/api/orders` | public | Checkout: atomic, safe to retry |
| `/api/health` | public | Health check |
| `/admin/` | public page | Dashboard; its data needs sign-in |
| `/api/admin/*` | owner | Sign-in, products, stock, invoices, sales |

- Uploaded photos are checked by their contents, limited to 3 MB and stored in the database. SVG uploads are refused because they can carry scripts.
- Colours share one stock count per product. The chosen colour is saved on each invoice line.
- Money is stored as whole paise. Every stock change is written to a ledger.
- Each store has its own database file, named by the store id.
- The dashboard is the source of truth after the first start: price, name and product changes appear in the shop on the next page load.

## Security

- 5 sign-in tries per visitor per 15 minutes. Hosted: 20 orders per visitor per 10 minutes.
- Hosted mode needs a 12+ character passcode and never prints or stores it in plain text.
- Strict security headers; no outside scripts, fonts or trackers.
- The API key is read from `config.txt`, which is git-ignored, and is only sent to the address in `LLM_BASE_URL`.

## Known limits

- No payments, shipping, email, customer accounts, roles or 2FA.
- One server process with one SQLite file. Rate limits reset on restart.
- Layout, films and sound are the same for every store.
- Setting names start with `VASTRA_`, after the original sample brand.
