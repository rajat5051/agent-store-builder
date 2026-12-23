# Agent-built store { Website } 

[![tests](https://github.com/rajat5051/agent-store-builder/actions/workflows/ci.yml/badge.svg)](https://github.com/rajat5051/agent-store-builder/actions/workflows/ci.yml)

**Would you let an AI approve its own work?** Here, it can't. Describe a shop in one sentence: one agent builds it, and another tests it and decides whether it ships.

**[See the live demo](https://vastra-store-usbk.onrender.com)** (free hosting: the first load can take a minute)

![Home page of the VASTRA sample shop](docs/images/shop.jpg)

| Products with live stock | Owner dashboard |
|---|---|
| ![Product grid with category filters](docs/images/products.jpg) | ![Dashboard with sales, low stock and top sellers](docs/images/dashboard.jpg) |

The pictures show the bundled sample store, VASTRA. The dashboard is a local copy with sample orders.

## How it works

```mermaid
flowchart TD
    A[Your idea] --> B[Coder: AI model]
    B -->|store draft| C{Verifier: plain code}
    C -->|blocked| D[Reviewer: AI advice]
    D --> B
    C -->|approved| E[Shop + dashboard]
```

- **Coder** (an AI model) writes the brand, copy, products and drawings.
- **Verifier** (plain code) checks the content, builds the real shop, places test orders, then approves or blocks it.
- **Reviewer** (an AI model) suggests fixes, but cannot change the verdict.

Needs only **Python 3.10+**. Nothing to install.

**A real run** (Gemini 3.1 Flash-Lite, brief: "Lehnga Rental Shop", about 10,000 tokens):

```
Coder:    Here is VastraVibe Rentals. Please check it.
Verifier: BLOCKED. 1 gap(s) to fix.
          products[5].svg: The drawing must use viewBox="0 0 600 750".
Reviewer: Change the `viewBox` attribute in the SVG tag to `0 0 600 750`.
Coder:    Here is VastraVibe Rentals. Please check it.
Verifier: APPROVED in round 2.
```

Results vary by model and brief.

## Why it needs guardrails

An AI can make a mistake and still approve its own work. So here it never gets to approve anything. In the run above, one drawing had the wrong size. The Verifier caught it, and the AI had to fix it before the store could ship.

Guardrails are the safety net around the AI:

| What can go wrong | What catches it |
|---|---|
| The AI writes something broken | The Verifier blocks it, and your current store is not changed |
| The AI says its work is fine when it isn't | Its opinion is ignored. Only the tests can approve |
| The AI repeats itself or makes no progress | The run stops on a repeated draft, or the same gaps three times in a row |
| The run takes too long or costs too much | Limits on rounds, tokens and time |
| The tests themselves can't run properly | A known-good sample is tested too. If it also fails, the run stops |

A safety net doesn't catch everything. Tests can't judge taste or whether the text is true, so a person should still look before publishing.

## Use it

```bash
git clone https://github.com/rajat5051/agent-store-builder.git
cd agent-store-builder
python start.py
```

This opens the sample shop at `http://localhost:8030/`. The dashboard is at `/admin/`; its passcode is printed in the terminal.

**To build your own store:**

1. Open `config.txt` (created on the first run) and paste your API key after `LLM_API_KEY=`. The default is Claude; get a key at [platform.claude.com](https://platform.claude.com). Other OpenAI-compatible providers such as OpenAI, Gemini, Groq and Ollama can be set there too.
2. Run:

```bash
python start.py "a small tea shop with a calm, green look"
```

| Command | What it does |
|---|---|
| `python start.py` | Open the current shop and dashboard |
| `python start.py "your idea"` | Build a new store, then open it |
| `python start.py --use runs/<time>/round-1.json` | Test and open a saved draft without calling the AI |
| `python start.py --check` | Test the current shop and dashboard |
| `python start.py --reset` | Go back to the sample store |

Each store keeps its own stock and orders. Every run saves the agents' conversation, gaps, tokens and cost in `runs/`.

### Safety limits

A run always ends. It stops at the first of these, and saves a report either way:

| Limit | Default | Setting in `config.txt` |
|---|---|---|
| Rounds | 5 (hard maximum) | `MAX_ROUNDS` |
| Tokens, input and output together | 100,000 | `MAX_TOTAL_TOKENS` |
| Whole run | 15 minutes | `MAX_MINUTES` |
| One answer | 240 seconds, then up to 2 retries | `REQUEST_TIMEOUT_SECONDS`, `MAX_RETRIES` |

See [why it needs guardrails](#why-it-needs-guardrails) for the other stops.

### Photos and colours

In the dashboard, open **Stock**, then **Edit** or **Add product**:

- Upload a product photo (JPG, PNG or WebP). It is shrunk in your browser first, which also removes hidden data such as location.
- Add up to 8 colours, each with its own optional photo. Buyers pick a colour in the shop, and it is saved on the order.

Photos are kept in the store's database. Stock is counted per product, not per colour.

## Put it online

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/rajat5051/agent-store-builder)

Render asks for one value: `VASTRA_OWNER_PASSCODE`, your dashboard password (12+ characters). To publish **your own** store, fork this repo, build the store, commit `store.json` and `web/`, and deploy your fork. The API key is only used on your computer and is not needed online.

Render's free plan sleeps when idle and **resets orders, stock and uploaded photos** on restart. To keep them, use a paid plan with a disk and set `VASTRA_DATA_DIR` to its path. `Dockerfile` works on other hosts.

## What is inside

| Path | What it is |
|---|---|
| `start.py` | The one command |
| `store.json` | The current store's content (`store.sample.json` is the original) |
| `agent/` | Coder, Verifier gate and the loop between them |
| `shop_pages/` | Turns `store.json` into the shop pages |
| `shop_server/` | Server, database, dashboard, security, release tests |
| `web/` | The built shop and dashboard |
| `tests/` | Automated tests: `python -m unittest discover -s tests` |
| `docs/design.md` | How it works |

## Settings for hosting

| Variable | Meaning |
|---|---|
| `VASTRA_PRODUCTION=1` | Requires a strong passcode, limits orders, logs requests |
| `VASTRA_OWNER_PASSCODE` | Dashboard password; changing it signs everyone out |
| `VASTRA_TRUST_PROXY=1` | Read visitor addresses from proxy headers. Only behind a proxy |
| `VASTRA_DATA_DIR` | Folder for the database |
| `VASTRA_ORDER_LIMIT` | Orders per visitor per 10 minutes (default 20, 0 = off) |

Backup: `python -m shop_server.backup`

## Limits

This is a **demo store**: no payments, shipping, email, customer accounts or 2FA. The page layout, films and sound are shared by every store; the agents change the content, products, drawings and accent colours. Read AI-written copy before you publish it.

## License

MIT. See [LICENSE](LICENSE).
