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

Prices are Adifli's final prices. A promotion is shown but never changes a
total. Items are read every minute and prices every 15 minutes.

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
