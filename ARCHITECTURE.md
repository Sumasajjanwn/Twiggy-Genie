# Architecture — Twiggy Genie

## System diagram

```mermaid
flowchart LR
  Web[Genie browser] -->|HTTPS bearer + SSE| API[FastAPI REST]
  API --> Agent[Constrained Genie state machine]
  Agent -->|Optional JSON intent plan| LLM[OpenAI-compatible LLM]
  Agent -->|SDK Streamable HTTP bearer| MCP[Official MCP FastMCP /mcp]
  External[Cursor / Inspector / MCP client] -->|HTTPS bearer| MCP
  MCP --> Domain[Trusted commerce domain]
  API --> Domain
  Domain --> Catalog[(Original JSON catalogue)]
  Domain --> DB[(SQLite persistent volume)]
  Domain --> Clock[Elapsed-time order simulator]
  API -->|SSE status updates| Web
  Friend[Guest with expiring invite] -->|Limited capability| API
```

The agent **does not call commerce mutations directly**. Its commerce calls initialize an official MCP ClientSession and go over Streamable HTTP to the same exposed `/mcp` endpoint used by external assistants. Profile and preference/session state are read via the trusted domain. The optional LLM outputs a narrow intent plan, never an order, access token, dish ID, or confirmation ID. In deterministic mode the app has no API-model dependency.

## Logical data model

| Entity | Primary key | Important relationships |
|---|---|---|
| restaurants (read-only JSON) | id | city, cuisine, coordinates, open flag |
| dishes (read-only JSON) | id | restaurant_id FK-like link, veg_type, allergens, spice, price |
| users | id | unique normalized email when registered, scrypt hash, profile JSON |
| tokens | hash | uid references users; expiry |
| carts | uid + dish | uid references users; quantity positive; catalogue dish ID |
| confirmations | hash | uid, cart+profile snapshot digest, expiry, consumed bit, high-value flag |
| high_challenges | uid | snapshot digest, expiry; ensures high-value preview precedes acknowledgement |
| orders | id | uid, immutable cart snapshot and creation time, cancelled flag |
| sessions | uid | pending confirmation, conversation filters, suggested alternative, latest order |
| group_invites | hash | owner uid, expiry; permits add only |

SQLite is used intentionally for a single-service competition MVP: transactions, constraints, persistence and easy reproducibility without a separate DB account. Use a single worker with a mounted persistent volume. At scale migrate to Postgres, Redis-backed rate limiting, shared locks, queue-backed lifecycle and independent services.

## Authorization and confirmation

1. Signup hashes password using scrypt with random salt. Login compares derived hash with constant-time equality.
2. Token endpoint issues a cryptographically random, opaque 7-day bearer token. Only its SHA-256 digest is stored; user ID is resolved server-side from it on every protected request.
3. In a transaction, validate each mutation: existing dish, restaurant open, same city, diet, allergen intersection, positive quantity and total within profile budget. Invalid mutation rolls back.
4. Preview revalidates all cart lines, computes a digest of canonical cart and profile, and creates an opaque random 5-minute confirmation ID. Only digest stored in confirmation table. New preview or cart/profile mutation invalidates old confirmations.
5. For total > ₹2,000, first preview yields no ID and stores an expiring snapshot challenge. Only a separate acknowledged preview of the same snapshot issues an ID. Chat requires a second explicit yes to place.
6. place_order verifies token owner, confirmation validity, expiry, used flag, current snapshot, high-value approval and rules in one transaction; then creates order, consumes confirmations and clears cart.
7. A raw external assistant must ask its human to approve the preview. A server can enforce the capability protocol, but cannot independently distinguish human consent from a malicious authenticated external client that deliberately invokes preview and place. Genie's own chat enforces human-message confirmation in code.

## Guardrails

- Every cart and order query is bound to authenticated uid; cross-user ID access returns a generic error.
- No raw restaurant description is returned by search/menu; eight injected descriptions remain unchanged in original dataset but are excluded from model context.
- No arbitrary model tool selection: only narrow JSON planning, then fixed control flow and trusted IDs retrieved by the real MCP client.
- Profile diet supports veg, Jain (veg AND jain_friendly), eggetarian (veg or egg), nonveg. Allergen names normalize against the catalogue vocabulary. Extra intent-level exclusions filter candidates; profile restrictions always enforce at mutation.
- Hard default budget applies to aggregate cart; a requested lower budget is applied to search and quantity edits. To raise budget the user must explicitly edit profile; profile update clears cart and invalidates pending confirmations.
- A group invite is a separate, hashed, one-hour limited capability to add items only. It cannot view owner address, cart, token or orders. Revocation and profile edits invalidate invitations; every guest add uses owner's normal safety/budget validation and invalidates confirmations.

## ETA & simulator

Haversine distance on latitude/longitude; ETA = dish prep minutes + ceil(distance / 25 km/h * 60) + 3 minute handoff buffer. Maximum item ETA is cart ETA (parallel preparation assumption). User may enter lat/lng for their address. Without coordinates, use a documented city-centre approximation. No geocoding provider or real traffic is used.

The dataset's is_open is authoritative; open_hours is descriptive, not current clock validation, because test fixtures use is_open. Order status derives from timestamp at 12-second intervals: PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED. This intentionally accelerated simulator is not live delivery. Cancellation allowed before OUT_FOR_DELIVERY; elapsed time computed on every read; no job runner required. SSE pushes status changes to web chat.

## Tradeoffs / known limitations

- Catalogue is finite; no invented items or automatic nonsafe substitutions. Alternatives require acceptance and a subsequent checkout confirmation.
- No real payment, dispatch, live geocoder, traffic, or physical allergen assurance. Dataset labels cannot establish cross-contamination safety.
- SQLite serialized writes; one process only. Token issuance endpoint intentionally public per contract: add abuse throttling and retention in production after coordinating evaluator requirements.
- No complete OAuth consent flow; authenticated MCP uses explicit per-user bearer token as required. SDK client and schemas tested. External desktop/Inspector UI configuration needs live-host validation.
- Optional hosted LLM, browser voice and live deployment require credentials/compatible browser and are not asserted as verified without actual runs. Model output is untrusted even after validation and may fall back to deterministic planner.
