# Adifli for Home Assistant

Your [Adifli](https://adifli.co.il) shopping lists in Home Assistant: each list
as a to-do list, and what it costs at your branch and nearby.

Version 0.1 reads lists and prices. Adding and ticking items from Home
Assistant comes in 0.2.

## What you get

For every list you choose:

| Entity | Shows |
| --- | --- |
| To-do list | The list's items, ticked as in the app |
| Basket at My Branch | What the list costs at your branch, in ₪ |
| Cheapest nearby | The lowest total nearby for the same items, and where |
| Possible saving | The difference between the two |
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
