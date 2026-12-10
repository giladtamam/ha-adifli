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
| v0.3 | Pick the exact product for a free-text item (below) | Built 8 Dec 2026; Configure offers the items on the Pi, a real pick is the owner's to try |
| v0.4 | Price alert / promotion events, a notification blueprint (below) | Done 8 Dec 2026: on the Pi nothing fired at install, and a promotion taken out of the store fired once after a restart. The blueprint and the alert event are covered by tests only (the account has no alert) |
| v0.5 | A dashboard card: prices, pictures, search and add, amounts (below) | Released 9 Dec 2026 |
| v0.6, v0.7 | The next level (below) | Planned 9 Dec 2026 |
| v1.0 | Brand images in the integration, a release, HACS default PR (below) | Icon and release v0.4.0 done 8 Dec 2026; the owner's `hacs/default` PR is what is left |

HACS default needs: public repo, GitHub releases, hassfest and HACS actions
green, description and topics on the repo, brand assets merged. The owner
submits the `hacs/default` PR themselves.

## v0.3: pick the product in Home Assistant

Direction (owner, 8 Dec 2026): daily use should not need the Adifli app.
The biggest gap after v0.2: an item added in Home Assistant is free text and
has no price until someone picks its exact product, which only the app can
do.

### What the user sees

- A new sensor per list, **Items without a price**: the number of unticked
  free-text items, with their names as an attribute. It is what tells people
  there is something to do (a dashboard shows it; an automation can notify).
- Settings, Devices & services, Adifli, **Configure**:
  1. **Which item?** The unticked free-text items of every selected list,
     as "item (list)". With none, the dialog says every item has its product.
  2. **Which product?** Up to 10 products the catalog finds for the item's
     name. Picking one goes back to step 1 without that item, so several are
     matched in one visit. After the last one the dialog says so and closes.
  - Only when the catalog finds nothing, or the name is shorter than 3 or
    longer than 120 characters (the search's limits): **Search for**, a text
    field to try other words, which leads to step 2.

Configure is for Home Assistant administrators only (all options flows
are). Other members add and tick; the administrator, or anyone in the app,
picks products. Accepted for v0.3.

No custom card and no service: the to-do card cannot show a picker, and a
custom card is a second deliverable (JS, its own HACS category).

### How

- Options flow (`async_get_options_flow`) that stores nothing. Every ending
  is `async_abort` (it changes no options and reloads nothing):
  `no_items`, `all_matched`, `not_loaded` (the entry is not loaded, so there
  is no coordinator), `reauth_needed`.
- Step 1 reads each selected list fresh from Adifli (not the last poll).
- Suggestions: `POST /v1/catalog/resolve` `{ text, branchId? }`, called when
  step 1 (or the search step) is submitted; its failures are errors on that
  step. `branchId` is `myBranch.branch.id` of the list's last price read,
  and only when `myBranch.status` is `current`: then the products are ones
  My Branch sells. Otherwise it is left out (an unknown or stale branch
  answers 400 or 503).
- Labels: the suggestion's `nameHe`; plus brand and size when the answer has
  them (a search with a branch returns neither; names carry them). As built,
  a `:kg` product is not marked: a selector's labels have no translation
  route, and produce is plain from its name.
- A product that is already an unticked item of that list is left out of the
  suggestions (the server allows the same product twice; the list should not
  get it by accident). When that leaves none, it counts as nothing found.
- `no_match` goes to the search step. As built there is no second try
  without the branch: a product My Branch does not sell would get no price
  there, which is what the pick is for. The server's model fallback is capped
  per account and shares the account's daily typed turns with the assistant;
  it is only reached on a search that found nothing, never in the
  background. The one exception, as built: a 400 on a search with a branch
  means the catalog no longer knows that branch, so the search runs once
  more without it; the next price read sets the branch right. A 503 is
  shown as "cannot be reached" and not retried.
- Matching replaces the item (Adifli has no "change product"). The replace
  of `todo.py` moves to the coordinator as one function that takes the new
  item's payload, so rename and match share it, and it first reads the list:
  when the old item is gone or ticked meanwhile, nothing is added and step 1
  shows "that item is no longer on the list". Then: add the item with
  `exactProductId` = the suggestion's `id`, the old notes; for an `:each`
  product the old `quantity` (an item that had a weight gets none, which is
  1); for a `:kg` product the old `estimatedWeightKg`, or `"1"` as the app
  sends. Delete the old item, then place the new one where it stood. Add
  first, so a failure never loses the item. A full list (200 items) answers
  409 on the add: shown as "refused", nothing changed.
- As built, when a step after the add fails, the list is read again: with
  the old item still there the new one is taken back, so a retry does not
  add the product twice; with the old item gone (the answer was lost, the
  removal was not) the replace counts as done; when the list cannot be read,
  both stay. Two items can be put right by hand, a lost one cannot.
  Known and left: when the add itself is applied but its answer is lost,
  both items stay and the free-text one is removed by hand.
- The suggestion's name goes into the coordinator's names at once, so the
  to-do never shows a product id while the price read is on its way. After a
  match the coordinator refreshes; the changed items make the price read run
  at once.
- Errors, on the step that was submitted, the flow stays open:
  unreachable, 429 or 503 ("cannot_connect"); 400 or 409 ("refused"). 401
  aborts with `reauth_needed` and starts reauth.
- Texts under `options.step`, `options.error`, `options.abort` (its own
  copies of the shared ones) and the sensor's name, in `strings.json`,
  `en.json`, `he.json`; a test compares the keys of the three files.
- README: "Prices for items you add", with the sensor and the three clicks.

### Next, not rejected

- Matching at add time when the catalog itself (`via: "catalog"`) finds
  exactly one product. Read after v0.3: how often that happens and whether
  it is the product people then keep.
- A custom card with the picker inline, for non-administrators.

### Not in v0.3

- Un-matching (product back to free text): a rename does it.
- Changing the amount of an item: the to-do entity has no field for it.

### Tests (network faked only)

- The sensor counts unticked free-text items and names them.
- Step 1 lists unticked free-text items of all selected lists, each with its
  list (the same name on two lists is two choices), and neither catalog
  items nor ticked ones; with none it ends with `no_items`; with the entry
  not loaded, `not_loaded`.
- Resolve gets the item's name; `branch.id` only when My Branch is
  `current`, and no branch when `myBranch` is null or unavailable.
- A name of 2 characters, and a `no_match`, lead to the search step; its
  text is searched; `via: "model"` results are shown like any other.
- A product already on the list is not offered.
- Picking an `:each` product: add with `exactProductId`, quantity, notes;
  delete; order with the new item in the old place, built from a list that
  changed in the app meanwhile; a refused order still succeeds. Picking a
  `:kg` product for an item with no weight sends `"1"`.
- The to-do shows the product's name right after the pick, before any price
  read.
- After a pick the flow is back on step 1 without that item; after the last
  one it ends with `all_matched`.
- The item deleted or ticked in the app between the steps: nothing is added,
  step 1 says so.
- 503 and 429 on resolve, 409 on add (full list), 401: each as above.
- Mutation checks on the new lines, as in v0.2.

## v0.4: events for promotions and price alerts

Direction as in v0.3: daily use without the app. The app tells people about
a promotion or a met price alert with a push; Home Assistant gets the same
moments as events, so an automation can notify a phone, speak or light up.

### What the user sees

- Per list, an event entity **New promotion**. It fires `started` once when
  an unticked item of the list starts to carry a promotion at My Branch.
  Attributes: `item` (name), `promotion` (the chain's text, verbatim),
  `ends` (the promotion's `validity.endsAt`), `restricted` (true when it has
  restrictions, a club or a card), `branch` (My Branch's name).
- Per connection, an event entity **Price alert**. It fires `met` once when
  one of the account's price alerts is met (its `met.at` is new). Attributes:
  `product`, `price` and `target` (₪ strings with agorot, as the sensors),
  `per_kg` (bool), `chain` and `branch` when the alert's `currentBest` is
  the branch that met it. It belongs to a device of its own, "Adifli" (the
  connection), since alerts are the account's and not a list's.
- A blueprint, `blueprints/automation/adifli/notify.yaml`: pick the event
  entities and what to do (an action selector; the default text is the item
  and the promotion, or the product and its price). README: a section
  "Notifications" with the import link and five lines of YAML for people who
  write their own.
- Price alerts are still set in the app (a Home Assistant session may only
  read them). The README says so in one line.

### How

- `event.py`, two `EventEntity` classes. Fire with
  `_trigger_event(type, attributes)` then `async_write_ha_state()` (checked
  against the developer docs, 8 Dec 2026). No device class: the three that
  exist are button, doorbell, motion. They are available whenever the
  integration is loaded, whatever the last poll did (the list entities' base
  follows the coordinator, so the promotion entity overrides `available`,
  and the alert entity, which has no list, has a small base of its own).
- The connection's device has the identifier `(adifli, <entry id>)`; setup
  keeps it when it removes the devices of lists no longer selected.
- What was already seen lives in a `Store` (`adifli.<entry id>`, version 1),
  not in entity state:
  - per list: My Branch's id at the last recorded read, the catalog
    products the list held then, and the promotions seen,
    `"<exactProductId>/<promotionId>"` to its `endsAt`. The product, not the
    item id: a rename, a pick or a re-add of the same product does not fire
    again. The price read names items by `itemId` only; the product and the
    tick come from the list read of the same poll, and a priced item no
    longer on the list is skipped. Free-text items have no price and so no
    promotion.
  - per alert id: the last `met.at` seen, with the alert's
    `targetPriceAgorot` and its area (latitude, longitude, radius).
- **Record only, fire nothing** (the read is the new baseline):
  - a list's first price read (after install, or after it was added by
    Reconfigure): it knows no products yet, so the next rule covers it;
  - a product the list did not hold at the last recorded read: an item just
    added, or just given its product, with a promotion that already runs is
    not news, and ten items added in the app are not ten notifications;
  - a price read whose My Branch id differs from the stored one (a new
    branch makes every promotion look new);
  - the first successful alert read;
  - an alert id not seen before, or whose target or area changed: the
    server stamps `met.at` at once when an alert is set or edited below
    today's price, and the app does not ring for that either. A real
    crossing within the same 15 minutes as an edit is missed; accepted.
- **No read at all** (nothing recorded, fired or dropped): a failed price
  read, and one whose `myBranch` is null or whose `myBranch.status` is not
  `current`. Otherwise the day My Branch's prices come back every promotion
  would fire at once.
- **Fire** `started`: same branch, a product the list already held, an
  unticked item whose product and promotion key is not stored. A ticked item's promotion is
  recorded without firing, so clearing the ticks after a shop sends nothing.
- **Fire** `met`: a known alert, same target and area, a `met.at` that
  differs from the stored one. (The server never clears `met`. Saving an
  alert in the app with the same target and area while it is below the
  price re-stamps `met.at` and fires; the contract cannot tell that apart.
  Accepted.)
- A promotion key is dropped only when its `endsAt` is past
  (`dt_util.parse_datetime`, compared with `dt_util.utcnow()`; the value
  carries its offset) **and** the current read no longer shows it. Alert ids
  no longer in the answer are dropped. At setup, lists no longer selected
  are dropped from the store, so a list taken out and added again starts
  with a recorded read.
- When it runs: "announce" is a coordinator listener added after the
  platforms are set up, so it runs after every poll, failed ones too. It is
  idempotent: each price read and each alert read is compared with the
  store once, at the first announce after it that is allowed to run; a poll
  with no new price read changes nothing for that list. The known products
  of a list are the products of the items that price read names (joined to
  the list read of the same poll), and are replaced only then, so an item
  added while price reads fail is still "not held" when they succeed again.
  It does nothing at all unless `hass.state is CoreState.running` (not in
  `starting` either): automations attach their triggers only
  once Home Assistant has started, and an event fired before that is seen
  by nobody and then stored as seen. After a restart the first poll after
  the start announces (within a minute). On a reload or a first install,
  Home Assistant is running, and setup also calls it once itself.
- An announce updates the store, hands each new event to the entity
  registered for it (a disabled entity has none: the event is dropped,
  which is what disabled means), then saves the store at once when it
  changed (`Store.async_save`; changes are rare). Fire, then save: a crash
  in between fires once more after the restart. Twice over never.
- An event entity's state is the time of its last event in milliseconds,
  and a state trigger ignores a change to the same state. Fires on one
  entity in one announce are therefore spaced 2 ms apart. The listener is
  a plain callback, so the announce runs as a task: the store in memory is
  updated before its first wait, so a refresh that lands during the waits
  (after a to-do write) cannot fire the same event again. The listener is
  removed on unload.
- Alerts have their own 15-minute clock in the coordinator, one
  `GET /v1/customer/price-alerts` per connection. A failed read keeps the
  last answer out of the comparison (nothing fires, nothing is recorded)
  and the lists update as usual; 401 is reauth as everywhere.
- Removing the entry removes its store.
- Blueprint: `mode: queued` (two events in one poll are two state writes,
  and the default mode would drop the second), a state trigger on the
  chosen event entities with `not_from: unavailable` and
  `not_to: [unavailable, unknown]` (Home Assistant shows a restored entity
  as unavailable until it is set up, an unloading one as unavailable, and
  one just enabled as unknown; none of these is an event). The first event
  ever comes from `unknown` and passes.
- README, one line: a promotion notifies for items that are on the list,
  unticked, when it starts; an item added later is not announced.
- Texts: `entity.event.<key>.name` and the event type names under
  `state_attributes.event_type.state`, in the three files.

### Not in v0.4

- Setting or changing alerts from Home Assistant: the server does not allow
  it for a Home Assistant session.
- "Cheaper nearby" events: the saving sensor already carries that, and a
  numeric-state trigger does the job.
- A promotion that ended: nobody acts on it.
- An event when a ticked item is unticked while its promotion runs.

### Tests (network faked only)

- Setup with promotions and met alerts already there fires nothing; a
  promotion that appears on a later price read fires once with the
  attributes above; the same read again fires nothing.
- Restart: with the store, nothing fires again. Set up while Home Assistant
  is not running, with a promotion that started while it was off: nothing
  fires and the store is untouched, also on a poll while the state is
  `starting`; once it is `running` the next poll fires it once, and an automation made from the blueprint runs
  its action once.
- An item added with a promotion that already runs (a product the list did
  not hold) fires nothing; a later new promotion on it fires.
- A price read with My Branch `unavailable` or null changes nothing in the
  store; when it is `current` again, promotions seen before fire nothing.
- A ticked item's promotion fires nothing, also after it is unticked.
- The same product under a new item id (after a pick) fires nothing.
- A promotion absent for one read and back fires nothing; one with a new
  `promotionId` fires. A key past its `endsAt` stays while the read still
  shows it and goes when it does not.
- A new My Branch id records and fires nothing; the next new promotion at
  that branch fires.
- A list whose first price read fails records on the first one that
  succeeds, without firing. A list added by Reconfigure the same; a list
  taken out leaves the store.
- An announce run twice over the same reads fires once. An item added
  while price reads fail fires nothing when they succeed again.
- Alerts: a known alert with a new `met.at` fires `met` with ₪ strings
  (`1290` agorot is `"12.90"`); the same `met.at` does not; `chain` and
  `branch` only when `currentBest.branchId` is `met.branchId`. A new alert
  that is already met, and one whose target or area changed with a new
  `met.at`, fire nothing. An alert read that fails at setup and succeeds
  later records without firing. A failed alert read leaves the lists
  updating; 401 starts reauth.
- The connection device and its entity survive a reload.
- Two promotions in one read: an automation made from the blueprint runs
  its action twice. A reload of the integration runs it not at all.
- Removing the entry removes the store.
- The blueprint loads through Home Assistant's blueprint schema, is
  `queued`, and its default texts name only attributes the events have.

### Done when

On the Pi, with the blueprint notifying the phone:
- both entities exist after the update, and nothing fired at install;
- one promotion key taken out of the store file and Home Assistant
  restarted: the promotion event fires once and the phone gets it;
- one alert's stored `met.at` changed in the store file and Home Assistant
  restarted: the alert event fires once (when the account has a met alert;
  otherwise this step is covered by the tests only, and the report says so).
A real promotion cannot be made to start on demand.

### As built (8 Dec 2026)

- `news.py` holds the comparison and the store; `event.py` the two entities.
- An announce also waits for a poll that succeeded: after a failed one the
  coordinator holds the old lists next to prices it may have read, and a
  read compared then would be used up against the wrong list.
- A stored promotion takes the end the latest read gives it, so one that is
  extended is not dropped at its first end.
- Dropping a list that is no longer selected is saved at once.
- Home Assistant gives a removed device and its entity their old ids and
  names back when they return, so keeping the connection's device at setup
  only avoids the churn.
- The blueprint's text for a met alert: product, price, "/ kg" when by
  weight, and the chain and branch when known.

## v0.5: the Adifli card

The owner's ask (9 Dec 2026): a nice list in Home Assistant with prices,
pictures and search. Plan rev 3, after reviews of 6 and 8.

### What the user sees

A dashboard card, "Adifli list", in the card picker. Its only setting is the
list (an Adifli to-do entity). Nothing to add under Resources.

- Top: the list's name, the total at My Branch with the chain's name, and,
  when another branch nearby is cheaper, one chip: "₪3.20 less at רמי לוי".
- A search field, "Add a product". Enter (or the search button) shows up to
  10 products, each with its picture, name, brand and size. A tap adds the
  product and closes the results. A product already on the list shows a
  tick. The last row adds the typed words as they are, without a product.
- To buy: each row has a checkbox, the picture, the name, the amount with
  − and +, and the row's total at My Branch. A promotion shows as a chip with
  its text. At amount 1 the − is a bin and removes the item.
- A free-text row has a basket icon and no price.
- Bought: one folded line, "Bought (3)"; open, a tap unticks, and "Clear"
  removes them all.
- English and Hebrew, by the language of the Home Assistant user; right to
  left with it, prices kept left to right. Colors come from the theme, so
  light and dark both work.

Search results carry no price: the catalog search does not give one. The
price shows on the row once the product is on the list (priced at once).
The owner is told this plainly.

### How

- **Served by the integration.** New `async_setup` (with `CONFIG_SCHEMA =
  cv.config_entry_only_config_schema(DOMAIN)`) registers
  `/adifli/adifli-list-card.js` as a static path (the file is
  `custom_components/adifli/www/adifli-list-card.js`, `cache_headers=False`)
  and the websocket commands. `manifest.json` gains `dependencies: ["http",
  "websocket_api"]` and `after_dependencies: ["frontend"]`: `frontend` as a
  hard dependency would need the `hass_frontend` package in the tests. When
  `"frontend" in hass.config.components`, `frontend.add_extra_js_url(hass, "<path>?v=<manifest
  version>")` makes every dashboard load the card; the version is bumped with
  every change to the JS (a test compares the version in the JS file's first
  line with the manifest's).
- **One file, no build, no library.** A plain custom element with a shadow
  root, `ha-card` and `ha-icon` from Home Assistant, theme CSS variables.
  Data reaches the page through `textContent` and attributes only, never
  `innerHTML`. Pictures: fixed 48 px box, `loading="lazy"`,
  `referrerpolicy="no-referrer"`, empty `alt` (the name is next to it), the
  basket icon on `error`. Buttons carry `aria-label`s. It registers in
  `window.customCards`, gives `getStubConfig` (the first entity whose
  `hass.entities[id].platform` is `adifli` in the `todo` domain),
  `getConfigForm` (an entity selector, `integration: adifli, domain: todo`),
  `getCardSize` and `getGridOptions`. These are checked on the Pi
  (2026.1.1), the oldest supported version.
- **The card's life.** It subscribes in `connectedCallback` (once it has
  `hass` and a config) and unsubscribes in `disconnectedCallback`, also when
  the subscribe answer is still on its way. A new `hass` object does not
  render anything: the card renders on a new view, on its own actions and
  when the entity's availability changes. When the subscription ends (the
  backend says `{"ended": true}` on unload) or subscribing fails, the card
  shows the list as "not available" and subscribes again when the entity is
  available again, trying at most once in 5 seconds. It subscribes with
  `resubscribe: false` and does it itself on the connection's `ready` event
  through the same retry, because after a restart the websocket is back
  before the entry is loaded. Checked on the Pi by restarting Home
  Assistant with the card open.
- **Websocket commands** (`card.py`), each with `entity_id` of an Adifli
  to-do entity, resolved through the entity registry to its loaded entry and
  list; any other entity, or an entry not loaded, is an error. `subscribe`
  needs read permission on the entity, the others control permission
  (`user.permissions.check_entity`), as the to-do services do.
  - `adifli/list/subscribe`: the list's view now and after a coordinator
    update that changed it (an equal view is not sent again); `{"ended":
    true}` when the entry unloads; unsubscribing removes the listener. The
    view is built by one pure function, `view(state, names, images)`:
    `{name, branch, total, priced, of, cheaper: {chain, saving} | null,
    items: [{id, name, done, amount, by_weight, product, image, total,
    promotion}]}`. Money is a string as Adifli gives it; the card adds ₪.
    No list state goes into entity attributes (the recorder limit).
  - `adifli/search` `{text}`: the picker's search, moved from the options
    flow into `coordinator.search(list_id, text)` and used by both: My
    Branch only while its prices are current, all the catalog when the
    branch is unknown to it. Answers `{products: [{id, name, brand, size,
    image, by_weight, on_list}]}`. The coordinator keeps the products it
    found in memory (the last 200, by id), so an add knows the name, unit
    and picture. At most 20 searches a minute per entry; more is the error
    `slow_down`, with no request (the search has a paid fallback with caps
    per account).
  - `adifli/add` `{product_id}`: a product from a search; one not found
    there is an error. The list is read first: the product already on it and
    unticked changes nothing; ticked, it is unticked; otherwise it is added
    as `exactProductId` with `quantity: 1`, or `estimatedWeightKg: "1"` for
    a product by weight. Its picture goes into the picture store.
  - `adifli/amount` `{item_id, amount}`: `quantity` 1 to 99 for a product by
    unit or a free-text item, `estimatedWeightKg` for one by weight (the
    card steps by 0.5 kg, from 0.5). The card shows the new amount at once
    and sends only the last value, 600 ms after the last tap. Until that
    write answers, the row shows the pending amount whatever views arrive.
    When it fails, the card draws the row again from the last view it got
    (an equal view is not sent twice, so it cannot wait for one). A card
    taken off the page sends a pending amount at once.
  - `add` and `amount` write through `coordinator.write(...)`: today's
    `AdifliTodoList._change` (error to translation key, reauth on 401, a
    refresh after success and after failure), moved to the coordinator and
    used by the to-do entity too.
  - Tick, untick, remove, clear bought, and "add as typed" are the existing
    to-do services (`todo.update_item`, `todo.remove_item`,
    `todo.remove_completed_items`, `todo.add_item`), called by the card with
    the item's id through `hass.callService`. No second write path, and
    Home Assistant shows their failures itself.
  - A failed `search`, `add` or `amount` carries its `translation_key`
    (`item_gone`, `cannot_connect`, `refused`, `connection_ended`,
    `slow_down`). The card loads the integration's `exceptions` texts
    (`hass.loadBackendTranslation("exceptions", "adifli")`) and shows the
    text for the key as a Home Assistant toast, or the error's own message
    when it has none.
  - A search answer that arrives after a newer search was sent is dropped.
    While an add is on its way the results do not take a second tap; they
    close on the add's answer (an add that changed nothing sends no view),
    and stay open with the typed words when it fails.
- **Pictures.** `images.py`: product id → picture link or "none, checked on
  <date>", in its own store file `adifli.<entry id>.images` (the news store
  is rewritten whole on every save), removed with the entry. It holds only
  products that are on a selected list: after a successful poll, ids on no
  list are dropped (a list that answered 404 keeps its pictures until it is
  taken out of the selection). Filled two ways:
  1. `adifli/add` saves the picture the search gave;
  2. for a product on a list with no entry: one search for its barcode (the
     digits of `gtin:<digits>:…`; checked live on 9 Dec 2026: the catalog
     finds the product itself), over all the catalog, not My Branch. The
     result with the same id gives the link; no such result is "none". It
     runs as one background task of the entry, started after a poll when
     products are missing and none is running: it goes through them one
     after another, 2 seconds apart, so a 40-item list has its pictures in
     a few minutes. Never inside the poll, never for an id that is not a
     `gtin`. "None" is not tried again for 30 days; a failed search stops
     the round and the product waits a day. These searches do not count in
     the card's 20 a minute. A barcode the catalog does not know may reach
     the paid fallback once: accepted, since the id came from the catalog
     and the 30 days bound it.
  Only `https` links are kept. A new picture is a changed view, so
  subscribers get it.
- **Texts.** The card's own small English and Hebrew tables in the JS file
  (Home Assistant does not load an integration's texts for custom cards,
  except the `exceptions` asked for above).

### Not in v0.5

- Prices in search results, and the cheaper branch per row: the first needs
  a price route for products that are not on a list.
- A picture field on the server's price read, which would replace the
  barcode search. It is a change to a `.strict()` contract that the phone
  apps parse, and a production deploy.
- Drag to reorder (the standard to-do card does it), notes editing, price
  alerts in the card.
- A build step, Lit, or a second card.

### Tests

Network faked only, as before.

- `async_setup` serves the JS file at the path; with `frontend` in
  `hass.config.components` and a `UrlManager` under
  `hass.data[DATA_EXTRA_MODULE_URL]` (the package itself is not installed
  for the tests) the extra URL carries the manifest's version, without it
  nothing fails; the
  JS file's version line equals the manifest's.
- `view`: a product by unit, one by weight, a free-text item, a ticked item,
  a promotion, no prices yet (`pricing` None), My Branch not current, a
  cheaper branch, a list gone from Adifli.
- `subscribe`: the view arrives at once and again after a poll that changed
  the list, not after one that did not; nothing is sent after unsubscribe;
  a reload of the entry sends `ended` and a new subscription works; an
  entity of another integration, an unknown one, an unloaded entry and a
  user without permission are errors.
- `search`: branch rule and fallback (the options-flow tests keep passing on
  the shared function), `on_list`, 2 characters refused without a request,
  the 21st search in a minute refused without a request, 503 and 429 as
  errors with their keys, 401 starts reauth.
- `add`: by unit, by weight, a product not from a search, one already on the
  list (nothing written), one ticked (unticked), 409 full list, the list
  read again afterwards, the picture saved.
- `amount`: quantity, weight, out of range refused without a request, an
  item gone.
- The to-do tests keep passing on the moved `write`.
- Pictures: the barcode search runs without a branch, once per product, one
  round at a time, outside the poll (a slow search does not delay it); a
  miss waits 30 days, a failure ends the round and waits a day; a 404 list
  keeps its pictures; a non-`gtin` id is never searched; a failing search
  leaves the poll successful; a product off the lists is dropped; the store
  survives a restart and a news save, and is removed with the entry; a
  non-https link is dropped.
- The three text files keep the same keys.
- The card, in CI: `tests/card/harness.html` loads the JS as a classic
  script (it has no imports; `file://` blocks modules) with a fake `hass`
  and asserts in the page; `tests/card/run.sh` runs it in headless Chrome
  (on the runner already) with `--dump-dom` and fails unless the page's
  result element says all passed. It asserts: rows, total and chip render from a view; a tick calls
  `todo.update_item` with the item's id; the bin calls `todo.remove_item`;
  three quick + taps send one `adifli/amount` with the last value, a view
  arriving meanwhile does not change the amount shown, a failed amount
  shows the old one again, and a card removed with a pending amount sends
  it; the connection's `ready` leads to a new subscription; Enter
  sends one `adifli/search`, a tap on a result one `adifli/add`, and a late
  answer of an older search is not shown; removing the card unsubscribes,
  also before the subscribe answer; `ended` leads to a new subscription; a
  product named `<img src=x onerror=...>` shows as text; a picture that
  fails shows the basket; Hebrew sets `dir="rtl"`; both text tables have
  the same keys. `validate.yml` gains this step.
- Looked at by eye, not asserted: screenshots of the harness in English and
  Hebrew, light and dark, at 360 px and 500 px.

### Done when

The tests, the card run, ruff and hassfest pass; the screenshots look
right; on the Pi (2026.1.1) the card is in the picker with its entity
selector, shows the real list with a picture and a price, a search adds a
product and it is removed again, at phone width; no errors in the log;
release v0.5.0.

### As built (9 Dec 2026)

Differences from the plan above, after the review of the built work (8/10):

- On the connection's `ready` the old subscription is dropped without an
  unsubscribe: its id belongs to the old connection and may be another
  subscription's on the new one.
- Words of 1 or 2 letters ("תה") are not searched, but the card offers them
  "as typed".
- An amount that is not a finite number is refused.
- A picture kept by an add is not pruned for 90 seconds, so a poll that read
  the list just before the add cannot take it away.
- Choosing another list in the card's settings sends a waiting amount to the
  old list and starts clean.
- The ticked checkbox is `aria-disabled`, not `disabled`, so the keyboard's
  focus stays on it.

Added the same day, after the owner saw the card on the real list ("not
images for all products", "should have autocomplete on search?"):

- **Products while typing.** Half a second after the typing stops (3 letters
  or more) the card searches by itself, through the same `adifli/search`, so
  with the same My Branch rule as Enter. The products already shown stay,
  dimmed, until the new ones arrive; a search by typing that fails says
  nothing; Enter on words already searched does not search again. One catalog
  search takes 2 to 4 seconds on the server, so the products follow the
  typing by that much. Words that find nothing may reach the server's paid
  fallback, as with Enter: bounded by its caps per account and by the 20
  searches a minute. (`GET /v1/catalog/suggestions`, the phone app's
  type-ahead, has no fallback, but a Home Assistant session may not call it
  and it cannot be limited to My Branch.)
- **Pick product, in the card.** Four of the five items on the owner's list
  were free text, so most rows had no picture and no price. A free-text row's
  picture box is a button: it opens the search with the item's name, and a
  tap on a product sends `adifli/add` with `replaces: <item id>`, which goes
  through `coordinator.replace_item` with the rule Configure uses
  (`matched_item`: amount, notes and place kept; only an item still to buy).
  While picking, the results say what for and offer no "as typed" row.
- A product the catalog has no picture for shows the basket; that is the
  catalog's data, not the card.

## v0.6 and v0.7: the next level

The owner's ask (9 Dec 2026, "do all"): everything on the list below. Plan
rev 3, after reviews of 6 and 8. It is five steps: three need nothing from the
server, one is a server ticket that only the owner deploys, and the last
uses it.

| Step | Where | What |
| --- | --- | --- |
| v0.6.0 | this repo | Cheaper elsewhere, Branches, remembered picks, text direction |
| v0.6.1 | this repo | Shopping mode with aisles, after a spike on the Pi |
| v0.6.2 | this repo | Regulars |
| Ticket 311 | the Adifli repo | Four routes opened to a Home Assistant session, two of them widened |
| v0.7 | this repo | Prices in search, suggestions for typing, pictures from the server, aisles by product type, a price alert from a row; each only when the server allows it |

No step waits for the ticket. v0.7 against a server without the ticket
behaves as v0.6 does.

### v0.6.0: what the user sees

1. **Cheaper elsewhere.** A row whose product is cheaper at a nearby branch
   shows it under the price: "₪1.20 less at רמי לוי". A product My Branch
   does not sell shows where it is and for how much: "₪24.90 at רמי לוי".
2. **Branches.** The chip at the top ("₪3.20 less at רמי לוי") becomes a
   button. It opens the same basket at the nearby branches: what the items
   My Branch prices cost at each, My Branch first, then cheapest first. A
   branch that lacks some of them says so ("2 of 3 items") and comes last.
   Read and close; nothing else.
3. **Remembered picks.** After a product was picked for the words "חלב"
   (in the card or in Configure), a new free-text item "חלב" shows a chip
   with that product's name. A tap puts the product in its place.
4. **Text direction.** One setting in the card's editor: auto, left to
   right, right to left. Auto is right to left when Home Assistant's
   language is, or when the first letter of the list's name is Hebrew or
   Arabic (the owner's case: English Home Assistant, Hebrew list).

### v0.6.0: how

- **The view grows**; nothing else changes on the wire.
  - Each unticked item: `cheaper: {chain, difference | null, price} | null`
    from the price read's `cheaperNearby` (`difference` is null when My
    Branch has no price for it; `price` is the total there), and
    `remembered: {id, name} | null`.
  - The view: `branches`, at most 8: `{chain, branch, total, priced, of,
    mine}`. `total` is that branch's sum for exactly the items My Branch
    prices (from `branches[].prices`, by index), which is how the server
    computes `basket.cheapest`: so the cheapest row's total is the chip's
    amount, and the list and the chip agree on screen. `of` is how many
    items My Branch prices, `priced` how many of those the branch has. My
    Branch is first, then the branches that have them all, cheapest first,
    then the others by how many they have. Empty when My Branch prices
    nothing.
- **Habits** (`habits.py`), a third store file `adifli.<entry id>.habits`
  with a version number, removed with the entry. In v0.6.0 it holds only
  `picks`: per plain words (lower case, final letters folded, as `_plain`
  in the phone app's `aisles.dart`) the product last picked for them, kept
  in the shape a search gives it (`id, nameHe, brand, size, imageUrl,
  pricingUnit`) plus `at`. At most 300; the oldest leave first. Written by
  `coordinator.habits.remember_pick(words, product)`, which both pick paths call:
  `adifli/add` with `replaces`, and Configure's product step.
- `remembered` is offered for an unticked free-text item whose plain name
  has a pick and whose product is not on the list unticked.
- `adifli/add` finds its product in `coordinator.found`, then in the habits
  store; the rest is the same code. A remembered product My Branch no
  longer sells is added and shows as not priced, like any other.
- **Branches** is a native `<dialog>` in the card's shadow root, opened
  with `showModal()`: the browser's top layer, so no ancestor of the card
  can clip it or sit above it, and Escape and the focus trap come with it.
  The dialog element is built once; a view that arrives while it is open
  redraws its rows in place, and it stays open at the same scroll position.
- `getConfigForm` gains `direction` (`auto`, `ltr`, `rtl`).
- The card stays one file with no build while it is under 1,600 lines; a
  test fails above that. The first answer is to move work into Python (as
  the aisles are); the second is ES modules served from the same folder,
  and with them `tests/card/run.sh` serves the harness from a local http
  server, since `file://` blocks modules. The JS first line and the manifest move
  to 0.6.0 together.

### v0.6.1: shopping mode

**Sees:** a cart button at the top opens the list full screen for the
store: the items to buy under aisle headings in walking order, each row one
big tick target with picture, name, amount and price, bought items gone
from view, "3 of 9" and the total at the top. Closing returns to the card.

**How:**

- **Spike first, on the Pi:** a native `<dialog>` with `showModal()`
  from inside a card, sized to the screen, in a sections view, a masonry
  view and a panel view, in desktop Chrome and at phone width. If the top
  layer holds there, shopping mode is that dialog. If it does not, the
  step stops and the owner hears what was seen; no `position: fixed`
  layer, and no `history.pushState` (a card taken off the page with the
  layer open would leave a dead entry in Home Assistant's router). Escape
  and the close button close it. The spike also ticks an item that fails
  (the network off) with the dialog open: Home Assistant shows a failed
  service call as a toast, which may sit under the top layer; if it does,
  the dialog gets its own one-line error. The Android companion app is the owner's
  check, on his phone, before the release note says it works there.
- **Aisles in Python** (`aisles.py`): a port of the phone app's table
  (`apps/customer-mobile/lib/shopping_mode/aisles.dart` in the Adifli repo:
  11 aisles in walking order, name fragments, first match wins, `=word`
  and fragments with a space as there, the same `_plain`). The view's items
  carry `aisle` (a key); the view carries `aisles`, the keys in walking
  order. The card has English and Hebrew labels for the 11 keys. pytest
  runs the cases of the Dart test file, copied; the file's header names
  the Dart source and its commit. By the name only in this step.
- Ticks go through the same `todo.update_item`.
- The screen is kept awake with `navigator.wakeLock` where the browser
  gives one (https, or localhost); asked on open and on `visibilitychange`,
  released on close, and a refusal is silent. The card promises nothing
  about it; the README says it needs https.

**As built (9 Dec 2026), and what the spike on the Pi saw**
(Home Assistant 2026.1.1, headless Chrome, a temporary dashboard that was
deleted after):

- `showModal()` from inside the card fills the screen in a sections view,
  a masonry view and a panel view, at phone width (412) and on a desktop
  (1280): `:modal`, nothing of the page above it, Escape closes, the
  keyboard returns to the cart. So shopping mode is that dialog.
- Home Assistant's toast is not seen while the dialog is open (it is under
  the top layer): the dialog has its own one-line error, cleared by the
  next tap.
- "Network off" in the browser's tools does not stop a tick that was
  already on the websocket: the item was ticked on the real list (and put
  back by hand). A check on a real list must not tap a row.
- The Android companion app was not tried: the owner's check.
- A view without `aisles` (an older Python side) lists the rows with no
  headings.

### v0.6.2: regulars

**Sees:** under the search field, while it is empty: up to 8 chips of what
is ticked most often and is not on the list now. A tap adds it.

**How:**

- The habits store gains `bought`: per key, `{count, day, at, product |
  name}`. The key is the exact product id, or `text:<plain words>` for a
  free-text item (four of the owner's five items were free text). A
  catalog product is kept in search shape (its name from the price read,
  never the id standing in for one; its picture from the pictures store at
  that moment; its unit from the item), so a chip can be drawn and added
  with no search, and its picture does not depend on the pictures store,
  which forgets products off the lists.
- **Counting.** A key counts when one of its items is unticked in one
  successful poll and ticked in the next, at most once per key per day
  (Home Assistant's local date; a mis-tap ticked again, or the same product on two lists, is one). The
  first successful poll after a start, a reload, a failed poll, or a list
  back from 404 is only a baseline. An item first seen ticked does not
  count. At most 300 keys; the least recently bought leave first.
- **Regulars** are the 8 highest counts (ties: latest) not on the list
  unticked. A count of 1 is enough: the chips fill as the list is used.
- A product chip sends `adifli/add`; a free-text chip calls `todo.add_item`
  with the name as it was last written.
- README: what was bought is counted in a file on the Home Assistant disk
  and goes nowhere else.

**As built (9 Dec 2026):** as above, with one change: an item that is on
the list ticked is not offered either. What was just bought would
otherwise show up as a chip the moment it is ticked; it is offered once the
bought items are cleared. A product whose name no price read gave is not
counted (its id would be the chip's text). The view carries `regulars` as
`[{id | null, name}]`.

### Ticket 311 (Adifli repo): what a Home Assistant session may also call

Written as `.scratch/israel-grocery-shopper/issues/311-home-assistant-card.md`
there, on branch `feat/311-home-assistant-card`. By its AGENTS.md: tests
first and red, query and response schemas in `packages/contracts`, `pnpm
verify:mr` green with `TEST_DATABASE_URL`, commits `scope: imperative
(311)`, a merge request that records the verified commit and the commands,
and a read-only check against production after the deploy. Merging deploys
production, so only the owner merges.

| Route | Change | For |
| --- | --- | --- |
| `POST /v1/lists/prices` | Allowed, as it is | Prices of the products a search found, at My Branch |
| `GET /v1/catalog/suggestions` | Allowed; optional `branchId`, as resolve takes it | Typing with no paid fallback behind half a word |
| `GET /v1/households/:householdId/lists/:listId/catalog-products` | Allowed; `?pictures=1` adds `imageUrl` to each product | Pictures without barcode searches, and `conceptHe` for aisles |
| `POST /v1/customer/price-alerts`, `DELETE /v1/customer/price-alerts/:alertId` | Allowed | An alert from a row |

- No response a released phone app parses changes shape: the Flutter
  parsers check exact key sets (`list_pricing_gateway.dart`,
  `household_list_gateway.dart:502`). The picture is behind `?pictures=1`,
  and a contract test pins the shape without it.
- `POST /v1/lists/prices` prices only; it reads no household data.
- **What this widens, said plainly in the ticket:** a leaked Home
  Assistant token can then also create price alerts up to the plan's cap
  (5 on the free plan) and delete alerts, including ones set on the phone.
  It cannot read or change the account, its locations, or its orders.
  `PATCH` (which also takes `area` and `paused`), `PUT …/visit` and
  `PUT …/active` stay closed: Home Assistant sets and removes, nothing
  more.
- `GET /v1/households/:householdId/branch` stays closed: the price read
  already names My Branch.
- Measured in the ticket, not promised here: how long suggestions with a
  `branchId` take next to resolve (with a branch the route reads the
  branch's catalog and gives no brand or size). The rule: typing moves to
  suggestions for the fallback's sake whatever the time; if it is slower
  than resolve by more than a second, it stays on resolve and the ticket
  drops that route.

### v0.7: what the user sees, when the server has ticket 311

- **Prices in search.** Each product found shows its price at My Branch
  and a promotion as a chip; one My Branch does not sell says so.
- **Typing** asks the suggestions route, so half a word never reaches the
  paid fallback. Enter still uses the full search, which understands loose
  words.
- **Pictures for every product at once**, not one barcode search at a time.
- **Aisles by product type**, not only by name.
- **Price alert.** A bell on a product row. One tap sets an alert at
  Adifli's own one-tap target (a little under the lowest price around);
  the bell fills and shows the target. A tap on a filled bell removes the
  alert, when the alert was set from this Home Assistant; one set on the
  phone shows a filled bell that does nothing (its target is the phone's
  to keep). The existing event and blueprint (v0.4) do the telling.

### v0.7: how

- **Errors first.** `api._request` reads the body of a 403 and raises
  `Forbidden(code)`; today every 4xx is one bare error. Only
  `Forbidden("home_assistant_forbidden")` means "this server does not
  allow it"; `customer_role_required` and any other 403 are ordinary
  refusals.
- **What the server allows** is remembered per feature (prices,
  suggestions, pictures, alerts), in memory: closed for 24 hours after
  that one 403, asked again after a reload of the entry. 429 and 5xx never
  close a feature. A closed feature behaves as v0.6: no prices in search,
  resolve for typing, barcode searches, no bell.
- **Typing:** `adifli/search` gains `typing: true`. It calls suggestions
  with `branchId` directly (not through `coordinator.search`, whose retry
  without a branch would swallow the 403); closed, it is resolve as today.
- **Prices of results** are a second, separate command, `adifli/priced`
  `{product_ids}`: the card asks once for a set of results that has stayed
  on screen for a second, so words still being typed are not priced. One
  `POST /v1/lists/prices` with My Branch, the smallest radius the contract
  takes, and each product as quantity 1 or 1 kg. Answers `{id: {price,
  promotion, sold}}`. At most 60 in 15 minutes per entry (the server gives
  an account 120, shared with the phone); a 429 from the server stops it
  for 15 minutes. Without My Branch, or closed, results simply have no
  prices.
- **Pictures:** one `catalog-products?pictures=1` read per list on the
  prices' clock (15 minutes, and at once when the list's products change).
  The barcode round runs only while that route is closed. `conceptHe` goes
  to `aisles.py` ahead of the name.
- **Alerts:** `adifli/alert` `{item_id, on}`. On: create with
  `{exactProductId, productName, area: {source: "device", latitude,
  longitude}, inAppOnly: true}`: no target, so the server's one-tap
  default applies, and `inAppOnly` so the phone does not also push what
  the Home Assistant event tells. Off: delete. The coordinates are Home
  Assistant's home location, the centre of the area the alert watches;
  a home never set is latitude and longitude both 0, and then the command
  is refused with its own message, and so are
  `price_alert_limit_reached`, `price_alert_exists` and
  `price_alert_target_required` (no price around to go under). After a
  write the alerts are read again at once, not on their 15-minute clock.
  The ids of the alerts this entry created are kept in the habits store;
  only those are deleted from here. The view marks rows `alert: {id,
  target, ours} | null`. README: the home
  location goes to Adifli when an alert is set, and only then.

**As built (10 Dec 2026),** on the branch `v0.7`. Nothing
was tried against a real server: ticket 311 is not deployed, so every
route below was answered by the tests' fake.

*The card is two modules* (first, before step 1). At 1,585 lines the card
had no room for v0.7. So
the second answer of v0.6.0: `adifli-list-card-texts.js` holds the words
(`TEXTS`, English and Hebrew) and the look (`STYLE`); `adifli-list-card.js`
imports it with the version in the link (`?v=<version>`), so a browser never
pairs a new card with old words. Home Assistant serves both files; the
test caps each at 1,600 lines; `tests/card/run.sh` serves the repository
on a free local port, since `file://` blocks modules.

What differs from the plan above:

- **Errors.** The code is read from the body of every refused 4xx, not
  only a 403 (the alert's 409 and 422 need it). A 404 carries none: it is
  `NotFound`, as before.
- **Prices of results.** A product's price is kept for 15 minutes per
  branch, so the same results are not asked for twice; a product no search
  found, or whose id does not end in `:each` or `:kg`, is not asked for;
  at most 20 products a command. A read that fails says nothing: the
  results stay without prices. By weight is told from the id's `:kg`.
- **Typing.** The answer of `adifli/search` gained `full` (false for
  suggestions): Enter on words whose results came from the suggestions
  runs the full search, also when Enter came while they were on their
  way. Without My Branch the suggestions are asked for all the catalog.
  With one, a refusal that is not that 403 (a 400, say: a branch the
  catalog no longer knows) is asked again without the branch, as the
  search does. A 404, a 429 and a 5xx fail the typing; they do not fall
  back to the paid search. Typing counts against the same
  searches-a-minute limit.
- **Pictures.** A picture the catalog has none for keeps the one a search
  gave. A list with no catalog product asks nothing. A failed read waits for the next 15 minutes.
- **Alerts.**
  - The bell shows only after the server answered a catalog read since
    the start (and neither feature is closed). A bell cannot be tried out
    without setting an alert, so without this a server that lacks the
    ticket would show bells until the first tap. This leans on ticket 311
    opening both together.
  - The view carries `alerts` (whether rows have bells) next to each
    row's `alert`. A ticked row has no `alert`.
  - A tap to remove an alert that was set on the phone is refused with
    the words of `price_alert_exists` ("set in the Adifli app, change it
    there"); the card does not send it.
  - A 404 on the delete is a success: the alert was removed in the app in
    that moment.
  - The alerts are read again also after a refusal. The ids kept in the
    habits store are pruned to the alerts that still exist, after a write.
  - An answer lost after the server set the alert leaves an alert this
    entry does not know as its own: it shows as the phone's, and is
    removed in the app.
  - When the alert was set and the read after it failed, the bell stays
    empty until the next poll; a tap in between gets `price_alert_exists`.
  - An item whose product has no name yet (no price read named it) is
    refused: the alert would be called by its id.
  - The target is shown inside the bell, as money only; for a product by
    weight it is per kilo, and the card does not say so.
  - `news.py` reads an alert's area with `get`: the area of an alert set
    from here may not have every key a saved location has.

What the server is assumed to do, not verified without a deployed ticket
311:

- A route it does not open to Home Assistant answers 403 with
  `{"error": "home_assistant_forbidden"}`, and every other refusal names
  its code in `error` the same way.
- `POST /v1/lists/prices` takes `{branchId, radiusMeters, items: [{itemId,
  exactProductId, quantity | estimatedWeightKg}]}`, with 2000 as the
  smallest radius, a weight as the string `"1"`, and any short string as
  `itemId`; it answers in the shape of a list's price read (`items[]` with
  `itemId`, `myBranch.estimatedTotal`, `myBranch.promotion.description`,
  `unpricedReason: "not_at_my_branch"`). 120 reads in 15 minutes an
  account.
- `GET /v1/catalog/suggestions?q=&branchId=` answers `{products}` in the
  shape `resolve` gives (`id, nameHe, brand, size, imageUrl,
  pricingUnit`), at most 10, and an unknown branch is a 400.
- `GET …/catalog-products?pictures=1` answers `{products: [{exactProductId,
  nameHe, conceptHe, imageUrl}]}`, and `conceptHe` is a word the aisle
  table knows.
- `POST /v1/customer/price-alerts` takes `area.source: "device"` with only
  a latitude and a longitude from a Home Assistant session, sets its
  default radius and its one-tap target when none is sent, and answers 201
  with `alert.id` and a `targetPriceAgorot` that is a number. Its
  refusals are 409 `price_alert_limit_reached`, 409 `price_alert_exists`
  and 422 `price_alert_target_required`.
- `DELETE /v1/customer/price-alerts/:alertId` answers 204 with no body,
  and 404 for one that is gone.
- The alert list (`GET /v1/customer/price-alerts`, open since v0.4) gives
  one alert per product at most, and an alert set from here in the same
  shape as one set on the phone (`area.latitude`, `longitude`,
  `radiusMeters` among its keys).
- `inAppOnly: true` stops the phone's push and nothing else: the alert is
  still listed and still met.

Not done: the review of the built work, the check on the Pi, the release,
and a look on a phone (the bell takes about 40 px of a row's width at 360).

**v0.7.1 (10 Dec 2026).** The bell squeezed the name: at 340 px a name
had 60 px and ran to four lines. The bell is now in the side column, in
a row with the price and before it, and keeps its place on a product
with no price. The name has about 100 px there; a row that already fitted is
about 14 px taller. The bell is 32 px and stands 6 px above the amount
buttons.

### Not in these steps

- Compact rows and hiding sections: settings nobody asked for.
- Back-button closing of shopping mode, unless the spike shows a safe way.
- Reordering by drag, notes, creating lists, choosing My Branch, changing
  an alert's target (remove it and set it in the app).
- A second card. A build step.

### Tests

- v0.6.0 backend: the view's `cheaper` (with a difference; not sold at My
  Branch; ticked item none), `branches` (the like-basket totals, the cheapest row equal to
  `basket.cheapest.amount`, the order, a branch lacking an item, the cap of
  8, none without a My Branch basket), `remembered` (by plain words with
  final letters folded; not for a ticked item, a product row, or a product
  already to buy); picks written by `adifli/add` with `replaces` and by
  Configure; `adifli/add` by a remembered product; the 300 cap; the store's
  version; it survives a restart and a save of the other two stores, and
  leaves with the entry.
- v0.6.0 card: the two cheaper lines; the chip opens Branches as a modal
  dialog and Escape closes it; a view arriving while it is open keeps it
  open at its scroll position with the new rows; a card taken off the page with it open
  closes it; the remembered chip sends `adifli/add` with `replaces`; each
  direction setting and auto by the first strong letter; the line cap.
- v0.6.1: the Dart aisle cases in pytest; view order and keys; in the
  harness: groups in walking order with "other" last, a tick calls the
  service and the row leaves, the counter, a fake `navigator.wakeLock`
  asked and released, a refusal silent, a card taken off the page while
  open, a view arriving while open. The spike's findings are written into this plan before the build.
- v0.6.2: a tick between two polls counts once; twice the same day once;
  the next day again; a start, a reload, a failed poll and a list back
  from 404 do not count; an item first seen ticked does not; the same
  product on two lists is one; free text by plain words; the product kept
  whole with a real name and its picture after the pictures store forgot
  it; caps; order and ties; not offered while on the list; chips add both
  kinds.
- Ticket 311: red first; the allowlist array and a call to each route by a
  Home Assistant session; `PATCH`, `visit` and `active` still 403;
  suggestions with and without `branchId`, an unknown branch 400;
  `catalog-products` with and without `pictures`, the shape without it
  pinned; an alert created and deleted by a Home Assistant session.
- v0.7: each feature open, and closed by that 403 (falls back, not asked
  again for 24 hours, asked again after a reload); a 403 with another code,
  a 429 and a 503 do not close it; prices joined to products, the 60 in 15
  minutes, the server's 429; pictures from the route and the barcode round
  staying quiet; `conceptHe` deciding an aisle; alerts: set, remove, the
  three refusals, a home at 0, 0, an alert from the phone not removed,
  alerts read again after a write.

### Done when

Each step: tests, card run, ruff, hassfest; an independent review of the
built work at 9 or more; on the Pi, the new things seen working on the
real list (for dialogs: in a sections, a masonry and a panel view, desktop
and phone width); a release. Ticket 311: the merge request is open and
green; the owner merges and deploys, then the read-only live check.

## v1.0: ready for the HACS list

Checked against the HACS and Home Assistant docs on 8 Dec 2026:

- Brand images now ship inside the integration (Home Assistant 2026.3 and
  later): `custom_components/adifli/brand/icon.png` (256) and `icon@2x.png`
  (512), `logo.png`. The brands repository no longer takes custom
  integrations, so there is no brands PR.
- A full GitHub release per version (v0.4.0 onward), the repo's description
  and topics, issues on, the licence (MIT, there), hassfest and the HACS
  action green without ignores.
- The `hacs/default` PR (one line in `integration`, alphabetical) must come
  from the repository owner's own account: the owner opens it. Everything
  before it is prepared here.

## Test install

Add the repo as a HACS custom repository for v0.1–v0.3.

## Open questions

- Home Assistant and HACS rules here (reauth, event entity, manifest keys,
  brands) are from memory: check each against the current developer docs
  when its milestone starts.

- Whether the Plus subscription unlocks anything here (default: no).
