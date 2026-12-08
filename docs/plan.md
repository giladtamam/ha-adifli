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
