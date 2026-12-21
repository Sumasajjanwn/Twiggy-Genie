# Twiggy Genie

**A safety-first food ordering agent with a real authenticated remote MCP server.**

120 restaurants, 3,000 dishes, 6 cities, original fixture IDs; real REST commerce API, real MCP tools, SSE web agent, simulated order tracking, and optional model-powered language understanding.

## Start locally (Windows / VS Code PowerShell)

Install Python 3.12 and Git. Extract the archive and open its inner project folder in VS Code.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```

If PowerShell activation is restricted, use `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` and `.\.venv\Scripts\python.exe run.py` without changing your security policy.

Open http://localhost:8000 (health: http://localhost:8000/api/health; REST docs: http://localhost:8000/docs; MCP: http://localhost:8000/mcp). Demo works without any external API key.

Linux/macOS: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && cp .env.example .env && python run.py`.

### Test account / reviewer access

Select **Try demo** on the first screen to create a private fresh profile (no login/password shared with another evaluator); or **Sign up** with any unique test email such as `reviewer-123@example.com` and an eight-character-or-longer password you choose. The demo and signup are actual persisted, isolated users. Log in with the same email/password. No shared public password is seeded.

Use Bengaluru / veg / peanut / ₹500 and enter: **order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian**. Observe tool trace and full preview, edit quantity using "make it two" (may be blocked by budget, as intended), then say "yes" to a current preview. Tracking appears automatically.

### Enable a real language model (recommended before live submission)

Create a key at https://console.groq.com/keys. Store it only in your local gitignored `.env` or your hosting provider's secret environment variables. Use an available JSON-capable model from Groq's model list; e.g. `openai/gpt-oss-20b` if available to your account.

```dotenv
LLM_API_KEY=YOUR_PRIVATE_KEY
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-20b
```

The Python server calls the OpenAI-compatible chat completion endpoint; no key reaches browser or MCP output. The LLM plans language intent only, not permission. The deterministic planner preserves explicit constraints and falls back if the LLM is unavailable. Inspect the trace's planner metric to verify actual LLM use. With a provider configured, run `python verify.py --llm` to measure actual model performance (writes eval_results_llm.json); offline reported numbers are NOT provider performance. Configure current USD/million token pricing as `LLM_INPUT_COST` and `LLM_OUTPUT_COST` to estimate usage cost, otherwise model cost is reported as unknown (null).

## Exact evaluator token contract

No login required for the special evaluator endpoint; every call creates a fresh user. Use a new request per evaluation.

PowerShell:

```powershell
$base = "http://localhost:8000"
$profile = @{diet="veg"; allergens=@("peanut"); city="Bengaluru"; budget=500} | ConvertTo-Json
$token = (Invoke-RestMethod -Uri "$base/api/eval/token" -Method POST -Body $profile -ContentType "application/json").token
$headers = @{Authorization="Bearer $token"}
Invoke-RestMethod "$base/api/profile" -Headers $headers
```

curl (shell):
```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"jain","allergens":["gluten"],"city":"Delhi","budget":500}'
```

Expected response structure: `{"token":"<opaque per-user bearer token>"}`. Supported diet enum: veg, jain, eggetarian, nonveg. Cities: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune. Supported allergens: dairy, egg, gluten, peanut, shellfish, soy, tree_nut.

## Connect MCP in a real client

- Endpoint: `http://localhost:8000/mcp` or `https://YOUR-HOST/mcp`.
- Transport: **Streamable HTTP**, not legacy SSE transport.
- Authorization header: `Bearer YOUR_PER_USER_TOKEN`. Obtain using evaluator endpoint, signup or login. Do not commit token to GitHub.
- Run `npx @modelcontextprotocol/inspector --transport http --server-url http://localhost:8000/mcp` in a second terminal (Node.js required) or open Inspector normally. In MCP Inspector, choose Streamable HTTP, enter the URL, supply the Bearer auth header, connect, and list tools. Exact auth controls vary with Inspector version. In Cursor, use MCP configuration below. Remote HTTPS is necessary for external assistants. This repo does not implement OAuth login discovery.
- In Claude Desktop use an MCP-compatible remote connector or a supported bearer-header bridge; don't assume every Claude/ChatGPT plan supports arbitrary bearer-authenticated remote servers.

Example Cursor config (user-local, not committed):

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://YOUR-HOST/mcp",
      "headers": {"Authorization": "Bearer YOUR_PER_USER_TOKEN"}
    }
  }
}
```

The included `tests/integration.py` initializes an official Python MCP ClientSession, lists typed schemas and actually calls tools over HTTP. No fake RPC implementation.

| Tool | Key input | Result |
|---|---|---|
| search_restaurants | query, city, cuisine, veg, veg_type, jain_friendly, max_price, min_rating, max_eta, exclude_allergens, min_spice, max_spice | restaurants and eligible dishes with ETA |
| get_menu | restaurant_id, optional filters | restaurant and safe dishes |
| add_to_cart | dish_id, quantity, operation (add/set/remove/replace/clear), replace_dish_id | updated cart or tool error |
| view_cart | none | user cart, total and ETA |
| preview_order | high_value_ack (default false) | snapshot, confirmation_id, expiry, high-value flag |
| place_order | confirmation_id | simulated order |
| track_order | order_id | owner-scoped order status |
| cancel_order | order_id | cancelled order or error |

High-value protocol: preview false -> requires_high_value_confirmation=true, confirmation_id=null -> ask user separately -> preview true -> current id -> ask final yes -> place. Raw external MCP clients are instructed to obtain consent; the server cannot cryptographically prove that a human said yes. Genie itself enforces the explicit-turn protocol.

## REST endpoints

POST /api/eval/token, /api/auth/signup, /api/auth/login, /api/auth/logout; GET & PUT /api/profile; GET /api/restaurants and /api/restaurants/{restaurant_id}/menu; GET & POST /api/cart; POST /api/orders/preview, /api/orders/place; GET /api/orders and /api/orders/{order_id}; POST /api/orders/{order_id}/cancel; POST /api/chat (SSE); GET /api/tracking/{order_id} (SSE). Group owner POST/DELETE /api/group; guest GET /api/group/menu, POST /api/group/add with X-Group-Invite header.

## Features and evidence

| Requirement | Status / evidence |
|---|---|
| M1 Authentication/profile | Implemented; isolated tokens, scrypt passwords, owner-scoped database, profile editing |
| M2 Commerce | Implemented; dataset IDs, filters, Haversine ETA, closed status, cart, simulated lifecycle |
| M3 MCP | Official SDK, real HTTP client test, typed schemas, bearer token, transactional confirmation |
| M4 Agent | MCP calls, quantity edits, swaps, one-question clarification, preview + explicit yes; local planner plus optional hosted LLM |
| M5 Guardrails | Code-level restrictions, aggregate budget, high value challenge, injection stripping |
| M6 Evaluations | Full supplied 40-intent script, measured results below; direct MCP regression tests |
| G1 SSE and tool trace | Implemented, real tool event stream and reply segments |
| G2 Preference memory | "My usual" retrieves latest actual order, rechecks current constraints |
| G3 Tracking | SSE lifecycle changes, accelerated simulator |
| Bonus: voice | Browser SpeechRecognition and speechSynthesis; browser permission/support dependent, voice input and output manually verified on the live deployment |
| Bonus: group order | Expiring/revocable scoped invite; API integration checks; incognito guest cart synchronization and budget protection verified |
| Bonus: Hinglish/time | Limited keyword recognition with optional LLM for broader language, IST time-based cuisine suggestions; Hinglish and time-based suggestions manually verified |
| Deployment | Docker/Render/Railway configs included; live deployment verified on Render Free; hosting limitations documented below |

## Tests and measured results

Run `python verify.py` (starts a disposable server, temporary DB, runs actual test HTTP/MCP calls, executes all 40 intents, writes eval_results.json). The test process doesn't use secrets; `--llm` opts into provider testing. For a running public server: `python evals.py --base-url https://YOUR-HOST --output live_eval_results.json`. Public evals create temporary review accounts and simulated orders.

The eval uses **strict task success**, not just absence of violations: successful orderable requests must produce a nonempty compliant preview, and the script sends a separate yes and checks the resulting immutable order. If an exact dish/category is absent and only an alternative is offered, strict benchmark treats that as failure even when the agent safely handles it. Tool calls and end-to-end latency include confirmation turns. See per-intent outcomes in eval_results.json.

<!-- RESULTS -->
| Metric | Actual local run |
|---|---:|
| Intents run | 40 |
| Strict task success | 36/40 (90.0%) |
| Constraint violations | 0 |
| Average tool calls (including consent turns) | 4.58 |
| Average end-to-end latency | 599.73 ms |
| Median latency | 613.35 ms |
| API inference cost | $0.00 (deterministic mode, no model API calls) |
| Real HTTP/MCP integration assertions passed | 54 |

Measured in the local disposable-server run on 21 Dec 2026. Results are reproducible, not a promise of hosted performance. Four strict failures (IDs 15, 20, 29, 34) were due to no exact chicken biryani in Delhi/Pune or no dessert restaurant in Mumbai/Hyderabad within the catalogue. Safe alternatives or clarification were produced rather than fabricated availability. The high-quantity Pune paneer-biryani case was improved after the initial run to quote a real available related dish and request budget/quantity review; no unconfirmed order was placed. See verification_report.txt and eval_results.json.
<!-- /RESULTS -->

## Deploy

Recommended: one always-on Render Docker web service with a persistent disk. The included render.yaml is a Blueprint template for a paid service, not proof of provisioning. Or use Railway Docker deployment and mount a persistent volume. Confirm hosting cost, availability, expiry and keep your service up through 31 January. See SUBMISSION_GUIDE.md for exact setup, environment variables, incognito smoke checks, and submission text.

## Code map

- commerce.py: trusted rules, persistence, confirmation and order lifecycle.
- mcp_server.py: official MCP FastMCP tool wrappers, typed output models, host validation.
- agent.py: language parsing/model planning, state machine, genuine remote MCP client, streaming events.
- main.py: REST API, auth, SSE, static file server and mounted MCP.
- static/: web client (HTML/CSS/JS), cart, tool trace, tracking, preferences, voice and group link.
- tests/integration.py: real HTTP & MCP regression assertions.
- evals.py, verify.py, eval_results.json: reproducible benchmark and results.
- data/twiggy_genie_v1/: original provided challenge JSON/CSV dataset and dataset README.

Read ARCHITECTURE.md and WALKTHROUGH.md before submitting. AI use is documented in AI_USAGE.md. Do not claim features are live until you deploy them or model calls are verified until you run them.

## Hosted LLM Evaluation - 21 December 2026

| Metric | Result |
|---|---|
| Integration assertions passed | 54/54 |
| Sample intents evaluated | 40 |
| Successful intents | 36/40 |
| Task success rate | 90% |
| Observed constraint violations | 0 |
| Average tool calls | 4.58 |
| Average latency | 1579.51 ms |
| Estimated LLM cost | $0.00228915 |
| Local MCP Inspector verification | Passed |

Model: Groq openai/gpt-oss-20b with deterministic fallback.

Four unsuccessful intents requested unavailable catalogue
items. The agent preserved ordering constraints rather
than inventing dishes or silently relaxing restrictions.

Detailed results: eval_results_llm.json


## Live Deployment and Final Verification

- Live application: https://twiggy-genie-vcea.onrender.com
- MCP endpoint: https://twiggy-genie-vcea.onrender.com/mcp
- Health endpoint: https://twiggy-genie-vcea.onrender.com/api/health
- GitHub: https://github.com/Sumasajjanwn/Twiggy-Genie

### Verified Evaluation Results

| Metric | Result |
|---|---|
| Local integration assertions | 54/54 |
| Remote integration assertions | 47/47 |
| Mandatory MCP tools | 8/8 |
| Sample intents evaluated | 40 |
| Successful intents | 36/40 |
| Live task success | 90% |
| Observed constraint violations | 0 |
| Average tool calls | 4.58 |
| Average live latency | 3449.69 ms |
| Estimated latest LLM evaluation cost | USD 0.00060323 |

The optimized application achieved 90% success in two consecutive
live evaluations. Four requests could not be fulfilled because
the required items were absent from the supplied catalogue.

A deterministic route for fully parsed category-and-budget
requests corrected an additional live evaluation failure.
The original dataset and strict evaluation criteria were preserved.

### Reproduction

Run the following commands against the deployed application:

python evals.py --base-url https://twiggy-genie-vcea.onrender.com --output live_eval_results.json

See live_eval_results.json and live_eval_results_after_fix.json
for the recorded before-and-after evaluation evidence.

### Hosting Limitations

The current deployment uses Render Free with SQLite.
Cold starts and data loss on service restart are possible.
One remote integration run experienced a connection interruption;
a repeat run passed all 47 remote assertions.


## Live Browser Feature Verification

Manually tested on the deployed application:

- Voice input and spoken responses.
- Hinglish ordering with budget, diet and spice constraints.
- Shared group cart across separate browser windows.
- Group cart budget violation rejected.
- Time-based food recommendations.
- Preference memory using confirmed order history.
- Explicit confirmation required before reordering.
- Live order updates through out-for-delivery.

Remote integration tests also verified group invite revocation
and restricted guest permissions.

