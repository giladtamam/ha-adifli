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
| v0.2 | Todo writes (add, tick, edit, move, remove; added items are free text), two-way sync by polling | Done 8 Dec 2026: add, tick and remove from Home Assistant show in the app |
| v0.3 | Pick the exact product for a free-text item (below) | An item added by voice gets its price after the user picks its product in Home Assistant |
| v0.4 | Price alert / promotion events, example automation blueprint in README | A phone notification fires from a real promotion |
| v1.0 | Brand icon PR to `home-assistant/brands`, HACS default PR | Listed in HACS |

HACS default needs: public repo, GitHub releases, hassfest and HACS actions
green, description and topics on the repo, brand assets merged. The owner
submits the brands and `hacs/default` PRs themselves; the Open Home Foundation's
AI policy applies to the brands repo.

## v0.3: pick the product in Home Assistant

Direction (owner, 8 Dec 2026): daily use should not need the Adifli app.
The biggest gap after v0.2: an item added in Home Assistant is free text and
has no price until someone picks its exact product, which only the app can
do.

### What the user does

Settings, Devices & services, Adifli, **Configure**. Two steps, repeated:

1. **Which item?** A list of the free-text items that are not ticked, of
   every selected list, as "item (list)". When there are none the flow says
   so and ends.
2. **Which product?** Up to 10 products the catalog finds for the item's
   name, as "name · brand · size" (a `:kg` product says "by weight"). First
   choice: "Keep as free text". Picking a product goes back to step 1, so
   several items are matched in one visit; closing the dialog ends it.

No custom card, no new entity, no service. The to-do card cannot show a
picker, and a custom card is a second deliverable (JS, its own HACS
category) for the same result.

### How

- Options flow (`async_get_options_flow`), which stores nothing: it only
  acts. The flow's last step is `async_abort(reason="done")`-style endings
  via "no items left"; picking "Keep as free text" also returns to step 1
  with that item left out for this visit.
- Suggestions: `POST /v1/catalog/resolve` `{ text, branchId }`, with
  `branchId` = `myBranch.branchId` of the list's last price read when it has
  one, so products are those My Branch sells. `no_match` shows "The catalog
  has nothing like this" with only "Keep as free text". The model fallback
  of the route is capped per account by the server; one call per item
  picked, never in the background.
- Matching replaces the item, as a rename does (Adifli has no "change
  product"): add an item with `exactProductId` = the suggestion's `id`, the
  old notes and tick; for an `:each` product the old `quantity` (a free-text
  item that had a weight gets quantity 1); for a `:kg` product the old
  `estimatedWeightKg`, or `"1"` as the app sends. Then delete the old item
  and put the new one in its place from the list as Adifli has it at that
  moment. This is `_replace` in `todo.py`, moved to the coordinator so the
  to-do entity and the flow share it. Add first, so a failure never loses
  the item.
- After a match the coordinator refreshes; the changed items make the price
  read run at once, so the sensors and the item's catalog name follow within
  seconds.
- Errors, as form errors on step 2, the flow stays open: Adifli unreachable
  or 429 ("cannot_connect"), list full or refused ("refused"), item gone
  (back to step 1 with the list re-read). 401 aborts with `reauth_needed`
  and starts reauth.
- Texts in `strings.json`, `en.json`, `he.json`.
- README: a "Prices for items you add" section with the three clicks.

### Not in v0.3

- Matching at add time. The resolver gives candidates and no confidence;
  a wrong product silently priced is worse than no price.
- Un-matching (product back to free text): a rename does it.
- Changing the amount of an item: the to-do entity has no field for it.
- A "items without a price" sensor or a repair notice. If people do not
  find Configure, add one then.

### Tests (network faked only)

- Step 1 lists unticked free-text items of all selected lists and neither
  catalog items nor ticked ones; with none, it ends saying so.
- Step 2 sends the item's name and My Branch's id, shows the suggestions,
  and with `no_match` only "Keep as free text".
- Picking an `:each` product: add with `exactProductId`, quantity, notes;
  delete; order with the new item in the old place, built from a list that
  changed in the app meanwhile. Picking a `:kg` product for an item with no
  weight sends `"1"`.
- A ticked state survives (covered by v0.2's replace tests once shared).
- After a pick the flow is back on step 1 without that item.
- 503 on resolve, 409 on add, 404 on the old item, 401: each as above.
- Mutation checks on the new lines, as in v0.2.

## Test install

Add the repo as a HACS custom repository for v0.1–v0.3.

## Open questions

- Home Assistant and HACS rules here (reauth, event entity, manifest keys,
  brands) are from memory: check each against the current developer docs
  when its milestone starts.

- Whether the Plus subscription unlocks anything here (default: no).
