# Adifli for Home Assistant: plan

A Home Assistant custom integration, `adifli`, distributed through HACS. It
brings a household's Adifli shopping lists into Home Assistant: a to-do entity
per list (so Assist voice can add items in Hebrew), basket price sensors, and
price-alert events for automations.

- Repo: `github.com/giladtamam/ha-adifli` (public).
- Server side: the Adifli API, ticket 310 (connect Home Assistant with a link
  code).
- Pricing: free. The goal is Adifli sign-ups from list keepers, not revenue.

## Adifli API it uses (exists on main today)

All under `https://api.adifli.co.il` with `Authorization: Bearer <token>`. A
bearer session needs no CSRF token (only cookie sessions do). Payload shapes
are the zod schemas in `packages/contracts/src` (`list-pricing.ts`, the
household list contracts) and `services/api/openapi/openapi.yaml`; read them,
do not guess.

Sign-in is a link code, never SMS: Adifli customers sign in with Google only
(`PHONE_SIGN_IN_MODE` is `link_only` in production and goes to `off`). The
user opens Adifli, Settings, "Connect Home Assistant", gets a code such as
`K7QM-4XRP` (10 minutes, single use) and types it into Home Assistant. The
sign-in and connection routes come with ticket 310; the rest exist on main.

| Need | Route |
|---|---|
| Sign in | `POST /v1/auth/home-assistant/exchange` `{ code }` returns `{ accountId, roles, expiresAt, token }`; 401 `invalid_link_code`, 429 `link_code_rate_limited` |
| Disconnect (entry removed) | `POST /v1/auth/logout` |
| Who am I / still valid | `GET /v1/auth/session` |
| Households | `GET /v1/households` |
| Lists (summaries) | `GET /v1/households/:householdId/lists` |
| A list with its items | `GET …/lists/:listId` |
| Items | `POST …/lists/:listId/items`, `PATCH`/`DELETE …/items/:itemId`, `PUT …/items/order`, `POST …/items/clear-done` |
| Check off | `PATCH …/items/:itemId` with `done` |
| Prices | `GET …/lists/:listId/prices` (`listPricingSchema`: My Branch, per-item prices, cheaper nearby, basket totals per branch) |
| Household Products (free-text items) | `GET`/`POST /v1/households/:householdId/products` |
| Free text to product | `POST /v1/catalog/resolve` |
| Price alerts (read) | `GET /v1/customer/price-alerts` |

These are all a Home Assistant session may call (ticket 310's table);
anything else is 403 `home_assistant_forbidden`. Not in it: finishing a
shopping trip (`…/completions`), changing alerts, and the live socket.

Facts that shape the design:
- A Home Assistant session slides: every use moves its end to 30 days later,
  so polling keeps it alive. It ends when the user disconnects it in Adifli,
  or after 30 days without use (Home Assistant off); then 401 starts reauth.
- The household routes require a Customer Account (not a Guest Account).
- Prices are final prices in ₪ as strings with agorot (`"12.90"`). Never add
  VAT wording. A Promotion is a badge and never changes a total.
- Live list updates (`/ws`) are closed to Home Assistant until a follow-up
  server ticket; poll.

## Home Assistant surface

| Platform | Entity | Source |
|---|---|---|
| `todo` | One per selected list: summary = item name, status = the item's `done`; from v0.2 create, delete, move and update of status and description (`notes`); a rename is delete plus add, since the API has none | list with items |
| `sensor` | `basket_my_branch` (₪; attributes: `branchName`, `matchedItemCount`, `totalItemCount`) | prices |
| `sensor` | `cheapest_nearby_total` (₪; attributes: `chainName`, `branchName`, `distanceMeters`) | prices `basket.cheapest`: the lowest total nearby for the items My Branch prices; My Branch's own total when no branch beats it |
| `sensor` | `potential_saving` (₪; unknown while My Branch prices nothing) | prices `basket.cheapest.saving`, or 0 when no branch beats My Branch |
| `sensor` | `items_on_promotion` (count; attributes: names + deal text) | prices `items[].myBranch.promotion` |
| `event` entity | `price_alert`: fires when an alert's `met.at` changes since the last poll, and when an item newly carries a Promotion. The last seen values are stored, so a restart does not fire again | price alerts, prices |

Attribute names are the contract's fields (`list-pricing.ts`); check them
there before use and drop any that is not in the payload.

Adding by voice: Assist calls `todo.add_item` with free text. As built in
v0.2, the item is always a free-text item: reuse the Household Product with
the same name, or create one, and add the item with `householdProductId`.
The resolver (`/v1/catalog/resolve`) is not used: it returns several
candidates and no confidence, and a wrong product silently priced is worse
than an unpriced item the user matches in the app.

## Integration layout

```
custom_components/adifli/
  __init__.py        setup/unload entry; one coordinator per entry, items
                     every minute, prices every 15 minutes, refresh after
                     every write
  manifest.json      domain adifli, config_flow true, iot_class cloud_polling,
                     integration_type service, requirements [], version,
                     codeowners, documentation, issue_tracker
  config_flow.py     user step: link code; pick household + lists;
                     reauth step (a new link code; aborts when the code
                     belongs to another account);
                     reconfigure step: change the lists
  api.py             thin aiohttp client over the routes above, typed errors
                     (AuthExpired, RateLimited, Unavailable)
  coordinator.py     DataUpdateCoordinator: items + prices
  todo.py  sensor.py  event.py
  strings.json  translations/en.json  translations/he.json
hacs.json            name, homeassistant minimum version, render_readme
tests/               pytest-homeassistant-custom-component
.github/workflows/   hassfest + hacs/action + pytest
```

Store only the bearer token, the account id (the entry's unique id) and the
chosen ids in the config entry. Removing the entry calls logout, so the
connection disappears from Adifli too; a failed logout never blocks the
removal. One entry per account (its households are picked inside it). 401 → `ConfigEntryAuthFailed` (starts reauth). 403 `home_assistant_forbidden` is a bug
in the integration: log it, never reauth. 429 → back off to the next interval. 503 `comparison_unavailable` → keep last data, mark
sensors unavailable after 2 misses.

## Testing rules (same as the Adifli repo)

- Red first: a failing test at the lowest useful boundary, then the fix.
- Fake only at the network boundary (`aioresponses` or the pytest-ha
  `aioclient_mock`); fixtures are real API payloads recorded from the
  production API with a test account, secrets and names stripped. Until
  ticket 310 is live, fixtures are built from the contract schemas and marked
  to be re-recorded.
- Assert through entities and services as HA exposes them, not internals.

## Milestones

| Version | Scope | Done when |
|---|---|---|
| v0.1 | Config flow (link code), reauth, coordinator, 4 sensors, read-only todo | Installed on the Pi via HACS custom repo, sensors match the app's basket |
| v0.2 | Todo writes, free-text resolve, two-way sync | "Add milk to the shopping list" in Assist shows up in the app |
| v0.3 | Price alert / promotion events, example automation blueprint in README | A phone notification fires from a real promotion |
| v1.0 | Brand icon PR to `home-assistant/brands`, HACS default PR | Listed in HACS |

HACS default needs: public repo, GitHub releases, hassfest and HACS actions
green, description and topics on the repo, brand assets merged. The owner
submits the brands and `hacs/default` PRs themselves; the Open Home Foundation's
AI policy applies to the brands repo.

## Test install

Add the repo as a HACS custom repository for v0.1–v0.3.

## Open questions

- Home Assistant and HACS rules here (reauth, event entity, manifest keys,
  brands) are from memory: check each against the current developer docs
  when its milestone starts.

- Whether the Plus subscription unlocks anything here (default: no).
