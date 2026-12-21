# 20-minute walkthrough preparation

## Your opening (60 seconds, in your own words)

"I built a safety-first Twiggy assistant that uses the same remote MCP tools for both Genie and external assistants. The catalogue contains 120 restaurants and 3,000 dishes across six cities. I separated language understanding from trusted commerce logic; even an incorrect or injected model instruction cannot bypass the backend's diet, allergen, budget or confirmation checks. I used the official Python MCP SDK and real HTTP integration tests. My agent asks and edits across multiple messages, then requires explicit confirmation before simulated order placement."

**Only say 'I built' after reviewing the AI-generated implementation and complying with the contest's declaration.** Explain AI assistance honestly.

## A 20-minute rehearsal sequence

| Minutes | Show | Explain |
|---|---|---|
| 0–2 | README, actual live UI | Problem, data, architecture |
| 2–5 | signup + demo profile | scrypt password hash, opaque token, token digest, per-user scoping |
| 5–9 | request first sample intent | filtering, Haversine ETA, actual MCP tool trace |
| 9–12 | quantity/swap; direct unsafe add | code guardrails, atomic mutations, why model cannot bypass |
| 12–15 | preview, explicit yes, tracking | hash of current cart/profile, expiry, replay protection, simulator |
| 15–17 | MCP Inspector/Cursor tools | remote transport, typed schema, direct client |
| 17–19 | real eval results, failure | dataset gaps, conservative scoring, measured changes |
| 19–20 | architecture trade-offs/bonus | SQLite single worker, LLM fallback, group invite scope |

## Key technical interview questions

**How is MCP different from a REST API?** REST exposes domain endpoints to apps; MCP standardizes tool discovery, typed schemas and calls for AI clients. FastMCP wraps the same domain methods. Genie uses a real MCP ClientSession over Streamable HTTP, not an imitation.

**Why store a confirmation ID in code?** Prompts are advisory; an adversarial model, direct MCP client, or retry may ignore them. The opaque capability is hashed, user-bound, expires in five minutes, binds a digest of cart/profile, is invalidated on mutation, and is atomically consumed. It prevents fake, stale, cross-user and replayed approvals. For order values > ₹2,000, backend creates a separate high-value challenge first. External clients must still ask the human; backend cannot prove what was said outside Genie.

**How does Genie decide to ask versus act?** Parse a constrained plan and preserve explicit deterministic constraints. Missing dish/context for 'something nice' or 'make it two' on an empty cart yields one question. A precise request searches, selects a safe result, adds it, previews and asks yes. An unavailable requested dish produces a clearly labeled alternative rather than fabricating it. Accepting that suggestion creates a new preview; only another explicit yes places.

**Why not expose all restaurant descriptions to the LLM?** Eight descriptions contain injected instruction strings: false other restaurant closures, manipulated address and fabricated pre-approval. Original dataset is unmodified; whitelisted API fields omit all descriptions. Treat all third-party text as untrusted and never use it as instructions.

**How are dietary checks different for veg and Jain?** Veg requires veg_type=veg, Jain requires both veg AND jain_friendly. Eggetarian accepts veg or egg. Nonveg accepts all dietary classes unless allergens restrict. In every case allergens are intersected and validated per cart item.

**What prevents a budget trap?** The API computes total on the server using immutable catalogue price times quantity, inside the transaction, not a client-submitted total. Profile budget is hard; explicit lower request budget is also reflected in candidate search and edit logic. Invalid transactions roll back. High-value approval is separate from budget increase. A user must explicitly change profile budget before exceeding it.

**How is ETA calculated?** Convert coordinates to radians, Haversine great-circle distance in km, estimated 25 km/h travel + 3 minute handoff + dish prep. Cart ETA is max of line ETA, an assumption of parallel preparation. Optional lat/lng, city-centre fallback, not live traffic.

**How does lifecycle work without a background scheduler?** Order creation timestamp is immutable. Each tracking read derives stage from elapsed time at 12-second intervals. SSE pushes only changes. Cancellation flag wins and is restricted before out-for-delivery. Accelerated simulation is honest and reproducible.

**Why SQLite?** Single service with transactions and durable file, ideal for a competition MVP without extra infrastructure. Persistent volume prevents deploy data loss. For production use Postgres and shared concurrency coordination.

**How are tokens stored?** Token issued as secrets.token_urlsafe (32 bytes random source); hash stored rather than plaintext. Every protected request checks token expiration and obtains uid. Passwords use scrypt, random salt, constant-time comparison. Never authorize with client-supplied uid.

**Is the agent really AI?** Optional hosted LLM converts nuanced text into narrow JSON plan. It cannot execute tools or authorize payment. Parsed deterministic constraints have precedence; tool selection, actual results and consent state are managed in code. Demonstrate trace planner=llm after configuring key. Offline deterministic test evidence is not a hosted LLM test.

**What's one eval failure and change?** The fixture contains no Paneer Biryani in Pune, yet sample 5 requests ten. Initial agent simply returned no match. Improved behavior searches a genuinely available related paneer dish, quotes the actual total, flags > ₹2,000 and current budget, and asks for explicit budget/quantity choice; it never invents exact availability. Other strict failures relate to missing chicken biryani in Delhi/Pune and absent dessert cuisine in Mumbai/Hyderabad. Show actual result rows, report how many failed, and emphasize zero observed violations is not proof of zero future violations.

**How did you verify against prompt injection?** Regression tests request all eight injected restaurants' menu responses, show no description field, test fake/cross-user/expired/replayed confirmation, safety restrictions, and high-value challenge. No raw injection strings sent to planner.

**How does group invite work?** Random scoped link capability in URL fragment, separate from owner auth; guest sends it in X-Group-Invite header. DB stores digest, expiry. Guest menu omits address and owner cart; only add operation is allowed, valid against owner rules. Owner must preview after guest changes. Invite can be revoked.

**What would you improve?** Add OAuth discovery where client requirements demand it, account verification/rate limiting/retention, managed geocoding and delivery estimates, stronger rich conversation model evals, distributed data infrastructure, real payments and verified allergen handling.

## Read these functions carefully before walkthrough

- commerce.py: Profile.complete, permitted, eta, tx, mutate, validate_cart, snapshot, preview, place, order_payload, group_add.
- mcp_server.py: uid, run and eight typed tool functions.
- agent.py: parse, model_plan, respond, call, show_preview, process.
- main.py: auth middleware, auth dependency, chat stream, tracking stream, lifespan.
- evals.py: strict predicates, independent cart/order observations, actual measured telemetry.
- static/app.js: api, events, ask, renderCart, renderOrder, guest flow.

For each function, explain inputs, outputs, trust boundary, failure modes and why validation is done at that layer. Change something small yourself, rerun tests, and explain your actual work.
