# Adifli for Home Assistant

Your [Adifli](https://adifli.co.il) shopping lists in Home Assistant: each list
as a to-do list, and what it costs at your branch and nearby.

You can add, tick, edit, move and remove items from Home Assistant, by hand
or by voice ("add milk to the shopping list"). An item added in Home
Assistant is a free-text item, with no price until you pick its exact
product (below).

Adifli has no rename, so renaming an item in Home Assistant replaces it with
a free-text item of the new name, in the same place and with the same
amount, notes and tick. A renamed catalog product loses its price until you
match it again in the app.

## The card

<img src="docs/images/card.png" width="360" alt="The Adifli list card">

A dashboard card with the list, the picture and price of each product, and
the total at your branch. Edit a dashboard → **Add card** → search for
**Adifli list** → choose the list.

- **Add a product:** type, and the products follow a moment after you stop
  (or press Enter). A tap on a product adds it with its price. The last row
  adds the words as you typed them, as an item without a price (1 or 2
  letters are not searched, only added as typed).
- **Pick the product of a typed item:** an item added as words, by voice or
  in the app, has no picture and no price. Tap the dashed box at its start,
  then the product: it takes the item's place, with its amount and notes.
- **Amount:** − and + on each row; at 1 the − removes the item.
- **Bought:** tick an item to move it under "Bought"; "Clear" removes them.
- **Cheaper elsewhere:** a row says when a nearby branch has the product for
  less. A chip at the top opens the same basket at the nearby
  branches: yours first, then the cheapest.
- **Shopping mode:** the cart at the top opens the list on the whole
  screen for the store: what is left to buy, by aisle in walking order,
  each row one big tick. On https the screen stays on while it is open.
- **Regulars:** under the empty search field, up to 8 chips of what you
  tick most often and is not on the list. A tap adds it.
- **Remembered products:** once you picked a product for "חלב", the next
  item written "חלב" offers it as a chip: one tap.
- **Prices in the search:** each product found shows its price at your
  branch a second after the results settle, a promotion as a chip, and
  "Not at" your branch for one it does not sell.
- **Pictures:** every product on the list has its picture from Adifli's
  catalog, read for the whole list at once.
- **Aisles by product type:** shopping mode puts a product in its aisle by
  what it is ("יוגורט"), and by its name only where the catalog does not say.
- **Price alert:** the bell on a product's row sets an Adifli price alert
  at Adifli's own target, a little under the lowest price around your home.
  The bell fills and shows the target; a tap on it removes the alert. An
  alert you set in the Adifli app shows as a filled bell too, and is
  changed only there. When the price is met, the **Price alert** event
  fires (see Notifications).
- **Text direction:** the card's only other setting. On auto, a list with a
  Hebrew name reads right to left also in an English Home Assistant.

The products you picked for your own words, and how often each item was
ticked, are kept in a file on your Home Assistant disk and go nowhere else.

The last four (prices in the search, pictures at once, aisles by type and
the bell) show when Adifli's server opens them to Home Assistant. Until
then the search shows no prices, pictures come one by one, aisles go by the
name, and there is no bell.

When you set a price alert, the location of your home in Home Assistant
goes to Adifli, as the centre of the area the alert watches. It is sent
then, and only then. Without a home location no alert is set.

The card is loaded with the integration; there is nothing to add under
Resources. After an update of the integration, refresh the browser once.

## Prices for items you add

The **Items without a price** sensor counts the items that still need their
product. To pick it: Settings → Devices & services → Adifli → **Configure**,
choose the item, then choose the product. The products offered are the ones
your branch sells. It goes back to the items, so you can do several in a row.
Only a Home Assistant administrator can open Configure; anyone can also pick
the product in the Adifli app.

## What you get

For every list you choose:

| Entity | Shows |
| --- | --- |
| To-do list | The list's items; add, tick, edit, move and remove them |
| Basket at My Branch | What the list costs at your branch, in ₪ |
| Cheapest nearby | The lowest total nearby for the same items, and where |
| Possible saving | The difference between the two |
| Items without a price | How many items still need their product picked, and which |
| Items on promotion | How many items carry a promotion at your branch, and which |
| New promotion (event) | Fires when a promotion starts on an item of the list |

And one for the connection: **Price alert** (event), which fires when one of
your Adifli price alerts is met.

Prices are Adifli's final prices. A promotion is shown but never changes a
total. Items are read every minute and prices every 15 minutes.

## Notifications

Home Assistant can tell you when a promotion starts on something on your
list, or when a price alert is met.

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fgiladtamam%2Fha-adifli%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fadifli%2Fnotify.yaml)

Import the blueprint, choose the events and what to do, for example a
notification to your phone with `{{ message }}` as its text.

To write your own automation, trigger on the event entity's state:

```yaml
triggers:
  - trigger: state
    entity_id: event.shopping_new_promotion
    not_from: unavailable
    not_to: [unavailable, unknown]
actions:
  - action: notify.mobile_app_my_phone
    data:
      message: "{{ trigger.to_state.attributes.item }}: {{ trigger.to_state.attributes.promotion }}"
```

A promotion event carries `item`, `promotion`, `ends`, `restricted` and
`branch`. A price alert event carries `product`, `price`, `target`, `per_kg`
and, when known, `chain` and `branch`.

A promotion notifies for items that are on the list, unticked, when it
starts; an item added later is not announced. Price alerts are set in the
Adifli app, or with the bell on a row of the card. Both are checked every 15
minutes.

## Install

1. In HACS, open the menu, choose **Custom repositories**, add
   `https://github.com/giladtamam/ha-adifli` as an **Integration**.
2. Install **Adifli** and restart Home Assistant.

## Connect

1. In the Adifli app, open **Settings** and choose **Connect Home Assistant**.
   It shows a code that works for 10 minutes. Don't give it to anyone.
2. In Home Assistant, go to **Settings → Devices & services → Add
   integration**, choose **Adifli** and type the code.
3. Choose the lists to bring in.

To change the lists later, open the integration and choose **Reconfigure**.
To disconnect, remove the integration, or press **Disconnect** in the Adifli
app. A connection that is not used for 30 days ends by itself; Home Assistant
then asks for a new code.

## Development

```sh
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/python -m pytest
tests/card/run.sh   # the card, in headless Chrome
```

The card is two modules, which a browser does not load from `file://`. For
a look by eye, run `python3 -m http.server 8000` in the repository and open
`http://127.0.0.1:8000/tests/card/harness.html?shot=he-dark-1-360`: the card
with made-up data (language, theme, search results open, width).

The plan is in [docs/plan.md](docs/plan.md).
