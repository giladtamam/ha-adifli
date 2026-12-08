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
Adifli app. Both are checked every 15 minutes.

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
```

The plan is in [docs/plan.md](docs/plan.md).
