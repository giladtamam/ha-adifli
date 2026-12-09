// adifli-list-card 0.6.3
// One Adifli list with pictures and prices, a catalog search, and amounts.
// A plain custom element: no build, no library. See docs/plan.md, v0.5.
(() => {
  const TEXTS = {
    en: {
      search: "Add a product",
      searching: "Searching…",
      nothing: "Nothing found",
      as_typed: "Add “{text}” as typed",
      less_at: "{amount} less at {chain}",
      priced: "{priced} of {of} priced",
      bought: "Bought ({count})",
      clear: "Clear",
      empty: "The list is empty",
      off: "The list is not available",
      kg: "kg",
      more: "More",
      less: "Less",
      remove: "Remove",
      close: "Close",
      on_list: "On the list",
      pick: "Pick a product for “{name}”",
      more_letters: "Type at least 3 letters",
      at: "{amount} at {chain}",
      use: "Use {product} for “{name}”",
      branches: "Branches",
      mine: "My branch",
      items_of: "{priced} of {of} items",
      often: "Bought often",
      shop: "Shopping mode",
      done_of: "{done} of {all}",
      all_done: "Everything is bought",
      failed: "That did not work. Try again",
      aisle_produce: "Fruit and vegetables",
      aisle_bakery: "Bread and bakery",
      aisle_dairy: "Dairy and eggs",
      aisle_meat: "Meat, chicken and fish",
      aisle_pantry: "Pantry",
      aisle_snacks: "Snacks and sweets",
      aisle_drinks: "Drinks",
      aisle_frozen: "Frozen",
      aisle_household: "Cleaning and paper",
      aisle_care: "Pharm and babies",
      aisle_other: "Other",
    },
    he: {
      search: "הוספת מוצר",
      searching: "מחפש…",
      nothing: "לא נמצא דבר",
      as_typed: "להוסיף ״{text}״ כמו שנכתב",
      less_at: "{amount} פחות ב{chain}",
      priced: "מחיר ל-{priced} מתוך {of}",
      bought: "נקנו ({count})",
      clear: "ניקוי",
      empty: "הרשימה ריקה",
      off: "הרשימה לא זמינה",
      kg: "ק״ג",
      more: "עוד",
      less: "פחות",
      remove: "הסרה",
      close: "סגירה",
      on_list: "ברשימה",
      pick: "בחירת מוצר עבור ״{name}״",
      more_letters: "כתבו לפחות 3 אותיות",
      at: "{amount} ב{chain}",
      use: "להשתמש ב{product} עבור ״{name}״",
      branches: "סניפים",
      mine: "הסניף שלי",
      items_of: "{priced} מתוך {of} פריטים",
      often: "נקנים הרבה",
      shop: "מצב קנייה",
      done_of: "{done} מתוך {all}",
      all_done: "הכול נקנה",
      failed: "זה לא הצליח. נסו שוב",
      aisle_produce: "ירקות ופירות",
      aisle_bakery: "לחמים ומאפים",
      aisle_dairy: "מוצרי חלב וביצים",
      aisle_meat: "בשר, עוף ודגים",
      aisle_pantry: "מזווה",
      aisle_snacks: "חטיפים ומתוקים",
      aisle_drinks: "משקאות",
      aisle_frozen: "קפואים",
      aisle_household: "ניקיון ונייר",
      aisle_care: "פארם ותינוקות",
      aisle_other: "אחר",
    },
  };
  const RTL = ["he", "ar", "fa", "ur"];
  const SEARCH_MIN = 3;
  const AMOUNT_WAIT = 600;
  const TYPING_WAIT = 500;
  const RETRY_WAIT = 5000;

  // The amount after a tap on + (1) or − (-1); null when − removes the item.
  const nextAmount = (amount, byWeight, direction) => {
    const step = byWeight ? 0.5 : 1;
    const next = Math.round((amount + direction * step) * 1000) / 1000;
    if (next <= 0) return null;
    return Math.min(next, byWeight ? 99.5 : 99);
  };

  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value === true ? "" : value);
    }
    node.append(...children.filter((child) => child));
    return node;
  };
  const icon = (name) => el("ha-icon", { icon: name });
  // Money reads left to right also inside Hebrew.
  const money = (amount, cls) =>
    el("bdi", { class: cls, dir: "ltr", text: `₪${amount}` });

  const STYLE = `
    :host { display: block; }
    [hidden] { display: none !important; }
    ha-card { padding: 16px; color: var(--primary-text-color); }
    button { font: inherit; color: inherit; background: none; border: 0;
      padding: 0; margin: 0; cursor: pointer; text-align: start; }
    button:disabled { cursor: default; }
    ha-icon { --mdc-icon-size: 22px; display: inline-flex; }
    .head { display: flex; flex-wrap: wrap; align-items: baseline;
      justify-content: space-between; gap: 4px 12px; }
    .title { font-size: 1.25rem; font-weight: 500; }
    .sum { display: inline-flex; align-items: baseline; gap: 6px;
      color: var(--secondary-text-color); }
    .sum .total { font-size: 1.25rem; font-weight: 600;
      color: var(--primary-text-color); }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
    .chips:empty { display: none; }
    .chip { display: inline-block; border-radius: 999px; padding: 2px 10px;
      font-size: 0.8rem; line-height: 1.5;
      color: var(--primary-color);
      background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
    .chip.good { color: var(--success-color, #2e7d32);
      background: color-mix(in srgb, var(--success-color, #2e7d32) 14%, transparent); }
    .chip.plain { color: var(--secondary-text-color);
      background: var(--secondary-background-color); }
    form { display: flex; align-items: center; gap: 4px; margin-top: 14px;
      border-radius: 999px; padding-inline: 14px 6px;
      background: var(--secondary-background-color); }
    input { flex: 1; min-width: 0; height: 44px; border: 0; outline: 0;
      background: none; font: inherit; color: var(--primary-text-color); }
    input::placeholder { color: var(--secondary-text-color); }
    input::-webkit-search-cancel-button { display: none; }
    form:focus-within { outline: 2px solid var(--primary-color); }
    .round { width: 36px; height: 36px; border-radius: 50%; flex: none;
      display: inline-flex; align-items: center; justify-content: center;
      color: var(--secondary-text-color); }
    .round:hover:not(:disabled) { background: var(--divider-color); }
    .results { margin-top: 6px; border-radius: 12px; overflow: hidden;
      border: 1px solid var(--divider-color); }
    .results:empty { display: none; }
    .result { display: flex; align-items: center; gap: 12px; width: 100%;
      padding: 8px 10px; min-height: 56px; box-sizing: border-box; }
    .result + .result { border-top: 1px solid var(--divider-color); }
    button.result:hover:not(:disabled) { background: var(--secondary-background-color); }
    .result.busy { opacity: 0.5; }
    .results.loading { opacity: 0.6; }
    .result.for { min-height: 0; padding-block: 6px; font-size: 0.85rem; }
    .muted { color: var(--secondary-text-color); }
    .rows { margin-top: 10px; }
    .row { display: flex; align-items: center; gap: 10px; padding: 8px 0;
      min-height: 56px; }
    .row + .row { border-top: 1px solid var(--divider-color); }
    .row.busy { opacity: 0.5; }
    .check { color: var(--secondary-text-color); }
    .check[aria-checked="true"] { color: var(--primary-color); }
    .pic { width: 48px; height: 48px; flex: none; border-radius: 10px;
      overflow: hidden; display: flex; align-items: center;
      justify-content: center; background: #fff;
      color: var(--secondary-text-color); }
    .pic.none { background: var(--secondary-background-color); }
    button.pick { color: var(--primary-color);
      border: 1px dashed var(--primary-color); box-sizing: border-box; }
    button.pick.on { border-style: solid;
      background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
    .pic img { width: 100%; height: 100%; object-fit: contain; }
    .what { flex: 1; min-width: 0; }
    .name { overflow-wrap: anywhere; line-height: 1.3; }
    .sub { font-size: 0.8rem; color: var(--secondary-text-color); }
    .what .chip { margin-top: 3px; }
    .side { flex: none; display: flex; flex-direction: column;
      align-items: flex-end; gap: 2px; }
    .price { font-weight: 600; }
    .amount { display: flex; align-items: center; }
    .amount .round { width: 32px; height: 32px; }
    .amount .round ha-icon { --mdc-icon-size: 18px; }
    .amount .n { min-width: 22px; text-align: center; font-size: 0.9rem;
      white-space: nowrap; }
    .fold { display: flex; align-items: center; gap: 8px; margin-top: 8px;
      padding-top: 8px; border-top: 1px solid var(--divider-color); }
    .fold .open { flex: 1; display: flex; align-items: center; gap: 4px;
      min-height: 36px; color: var(--secondary-text-color); }
    .fold .clear { color: var(--primary-color); font-weight: 500;
      padding: 6px 8px; }
    .done .name { text-decoration: line-through;
      color: var(--secondary-text-color); }
    .done .pic { opacity: 0.6; }
    .note { margin-top: 14px; color: var(--secondary-text-color); }
    .note:empty, .boughtrows:empty { display: none; }
    button.chip { cursor: pointer; }
    /* The card's own words read in their language's direction, also in a
       card turned the other way by its list's name. */
    .chip.good, .chip.plain, .elsewhere, .fold .open span, .clear,
    .result.muted, .typed .what, .sheet .title, .note, .n, .aisle,
    .shop .failed, .shop .count {
      direction: var(--said, inherit); unicode-bidi: isolate;
      text-align: -webkit-match-parent; text-align: match-parent; }
    .elsewhere { margin-top: 2px; }
    .chip.use { margin-top: 3px; border: 1px dashed var(--primary-color); }
    dialog.sheet { border: 0; padding: 0; border-radius: 16px;
      width: min(92vw, 420px); max-height: 80vh; overflow: auto;
      color: var(--primary-text-color);
      background: var(--card-background-color, #fff); }
    dialog.sheet::backdrop { background: rgba(0, 0, 0, 0.5); }
    .sheet .bar { position: sticky; top: 0; display: flex;
      align-items: center; justify-content: space-between;
      padding: 12px 12px 8px 16px; padding-inline: 16px 12px;
      background: inherit; }
    .sheetrows { padding: 0 16px 12px; }
    .sheetrows .row { justify-content: space-between; }
    .sheetrows .what .chip { margin-inline-end: 6px; }
    .sheetrows .row.mine .name { font-weight: 600; }
    .chips button.chip { min-height: 28px; }
    .regulars { margin-top: 8px; }
    .chip.often { min-height: 28px; max-width: min(100%, 14em); overflow: hidden;
      text-overflow: ellipsis; white-space: nowrap; font: inherit;
      font-size: 0.85rem; color: var(--primary-text-color);
      background: none; border: 1px solid var(--divider-color); }
    .chip.often.busy { opacity: 0.5; }
    .head .end { display: inline-flex; align-items: center; gap: 4px; }
    .shopper { color: var(--primary-color); }
    /* Shopping mode: the whole screen, in the browser's top layer. */
    dialog.shop { border: 0; padding: 0; margin: 0; inset: 0;
      width: 100vw; max-width: none; height: 100vh; height: 100dvh;
      max-height: none; overflow: auto; box-sizing: border-box;
      color: var(--primary-text-color);
      background: var(--card-background-color, #fff); }
    .shop .bar { position: sticky; top: 0; z-index: 1; display: flex;
      align-items: center; gap: 12px; padding: 10px 16px;
      padding-top: calc(10px + env(safe-area-inset-top, 0px));
      background: inherit; border-bottom: 1px solid var(--divider-color); }
    .shop .count { flex: 1; font-size: 1.25rem; font-weight: 500; }
    .shop .failed { padding: 8px 16px; color: var(--error-color, #b00020); }
    .shop .failed:empty { display: none; }
    .shoprows { padding: 0 16px 24px; }
    .aisle { margin-top: 18px; font-size: 0.85rem; font-weight: 600;
      color: var(--secondary-text-color); }
    button.shoprow { display: flex; align-items: center; gap: 12px;
      width: 100%; min-height: 72px; padding: 10px 0; border: 0;
      background: none; color: inherit; font: inherit; text-align: start;
      cursor: pointer; }
    button.shoprow + button.shoprow { border-top: 1px solid var(--divider-color); }
    button.shoprow.busy { opacity: 0.4; }
    .shoprow .pic { width: 56px; height: 56px; }
    .shoprow .name { font-size: 1.1rem; }
    .shoprow .tick { flex: none; color: var(--secondary-text-color);
      --mdc-icon-size: 32px; }
    .shop .note { padding: 0 16px; }
  `;

  class AdifliListCard extends HTMLElement {
    static getStubConfig(hass) {
      const entity = Object.keys((hass && hass.entities) || {}).find(
        (id) => id.startsWith("todo.") && hass.entities[id].platform === "adifli",
      );
      return { entity: entity || "" };
    }

    static getConfigForm() {
      return {
        schema: [
          {
            name: "entity",
            required: true,
            selector: {
              entity: { filter: { integration: "adifli", domain: "todo" } },
            },
          },
          {
            name: "direction",
            selector: {
              select: {
                mode: "dropdown",
                options: [
                  { value: "auto", label: "Auto" },
                  { value: "ltr", label: "Left to right" },
                  { value: "rtl", label: "Right to left" },
                ],
              },
            },
          },
        ],
        computeLabel: (schema) =>
          ({ entity: "List", direction: "Text direction" })[schema.name],
      };
    }

    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._view = undefined; // undefined: none yet; null: the list is gone
      this._lost = false;
      this._sub = null;
      this._triedAt = 0;
      this._retry = null;
      this._pending = new Map(); // item id -> { amount, timer, sending }
      this._ticking = new Set();
      this._results = null;
      this._searching = false;
      this._searched = "";
      this._serial = 0;
      this._adding = null;
      this._picking = null;
      this._words = "";
      this._typing = null;
      this._open = false;
      this._failed = false; // the last tick did not reach Adifli
      this._lock = null; // the screen's wake lock, in shopping mode
      this._onReady = () => {
        // The websocket is back, maybe before Adifli is loaded again. The old
        // subscription died with the old connection: its id may be someone
        // else's by now, so it is dropped without a word to the server.
        this._unsubscribe(false);
        this._subscribe();
      };
    }

    setConfig(config) {
      if (!config) throw new Error("no configuration");
      const changed = this._config && this._config.entity !== config.entity;
      if (changed) {
        // Another list: nothing of the old one stays, and an amount still
        // waiting goes to the list it was tapped on.
        this._flush();
        this._unsubscribe();
      }
      const redraw = this._config && this._config.direction !== config.direction;
      this._config = config;
      if (redraw && !changed) this._draw();
      if (changed) {
        if (this._branches && this._branches.open) this._branches.close();
        if (this._shop && this._shop.open) this._shop.close();
        this._pending.clear();
        this._ticking.clear();
        this._serial += 1;
        this._searching = false;
        this._results = null;
        this._searched = "";
        this._adding = null;
        this._picking = null;
        this._words = "";
        clearTimeout(this._typing);
        this._open = false;
        this._lost = false;
        this._view = undefined;
        this._triedAt = 0;
        if (this._input) this._input.value = "";
        this._draw();
        this._subscribe();
      }
    }

    // Sends the amounts still waiting for their 600 ms now.
    _flush() {
      for (const [id, pending] of this._pending) {
        if (pending.timer) {
          clearTimeout(pending.timer);
          pending.timer = null;
          this._sendAmount(id);
        }
      }
    }

    set hass(hass) {
      const first = !this._hass;
      const connection = this._hass && this._hass.connection;
      this._hass = hass;
      if (hass.connection !== connection) {
        if (connection) connection.removeEventListener("ready", this._onReady);
        if (this.isConnected) hass.connection.addEventListener("ready", this._onReady);
      }
      const available = this._isAvailable();
      const language = hass.language;
      if (first || available !== this._available || language !== this._language) {
        this._available = available;
        this._language = language;
        this._draw();
      }
      if (!this._sub) this._subscribe();
    }

    get hass() {
      return this._hass;
    }

    connectedCallback() {
      if (this._hass) this._hass.connection.addEventListener("ready", this._onReady);
      this._draw();
      this._subscribe();
    }

    disconnectedCallback() {
      if (this._hass) this._hass.connection.removeEventListener("ready", this._onReady);
      clearTimeout(this._retry);
      clearTimeout(this._typing);
      this._retry = null;
      if (this._branches && this._branches.open) this._branches.close();
      if (this._shop && this._shop.open) this._shop.close();
      this._awake(false);
      // An amount still waiting is sent now, not lost.
      this._flush();
      this._unsubscribe();
    }

    getCardSize() {
      return 6;
    }

    getGridOptions() {
      return { columns: 12, min_columns: 6, rows: "auto" };
    }

    // ---- the subscription ----

    _isAvailable() {
      const state =
        this._hass &&
        this._config &&
        this._config.entity &&
        this._hass.states[this._config.entity];
      return Boolean(state) && state.state !== "unavailable";
    }

    _subscribe() {
      if (this._sub || !this.isConnected || !this._hass || !this._config) return;
      if (!this._isAvailable()) return;
      const wait = RETRY_WAIT - (Date.now() - this._triedAt);
      if (wait > 0) {
        if (!this._retry) {
          this._retry = setTimeout(() => {
            this._retry = null;
            this._subscribe();
          }, wait);
        }
        return;
      }
      this._triedAt = Date.now();
      const hass = this._hass;
      if (!this._texts && hass.loadBackendTranslation) {
        this._texts = true;
        Promise.resolve(hass.loadBackendTranslation("exceptions", "adifli")).catch(
          () => {},
        );
      }
      const sub = { unsub: null, dead: false };
      this._sub = sub;
      hass.connection
        .subscribeMessage(
          (message) => {
            if (!sub.dead) this._message(message);
          },
          { type: "adifli/list/subscribe", entity_id: this._config.entity },
          { resubscribe: false },
        )
        .then(
          (unsub) => {
            // Taken off the page while the answer was on its way.
            if (!sub.dead) sub.unsub = unsub;
            else if (!sub.silent) Promise.resolve(unsub()).catch(() => {});
          },
          () => {
            if (!sub.dead) this._ended();
          },
        );
    }

    _unsubscribe(tell = true) {
      const sub = this._sub;
      if (!sub) return;
      this._sub = null;
      sub.dead = true;
      sub.silent = !tell;
      if (tell && sub.unsub) {
        try {
          Promise.resolve(sub.unsub()).catch(() => {});
        } catch (_error) {
          // The connection is gone, and the subscription with it.
        }
      }
    }

    _ended() {
      // Home Assistant ended it: there is nothing left to unsubscribe from.
      this._unsubscribe(false);
      this._lost = true;
      this._draw();
      this._subscribe();
    }

    _message(message) {
      if (message.ended) {
        this._ended();
        return;
      }
      this._lost = false;
      this._view = message.view;
      this._draw();
    }

    // ---- what the user does ----

    _t(key, values = {}) {
      const table = TEXTS[this._language] || TEXTS.en;
      return (table[key] || TEXTS.en[key]).replace(
        /\{(\w+)\}/g,
        (_match, name) => values[name],
      );
    }

    _say(error) {
      const key = error && error.translation_key;
      const text =
        (key &&
          this._hass.localize &&
          this._hass.localize(`component.adifli.exceptions.${key}.message`)) ||
        (error && error.message) ||
        String(error);
      this.dispatchEvent(
        new CustomEvent("hass-notification", {
          detail: { message: text },
          bubbles: true,
          composed: true,
        }),
      );
    }

    _send(type, data) {
      return this._hass.connection.sendMessagePromise({
        type,
        entity_id: this._config.entity,
        ...data,
      });
    }

    _service(service, data) {
      // Home Assistant shows a failed service call itself.
      return Promise.resolve(
        this._hass.callService("todo", service, data, {
          entity_id: this._config.entity,
        }),
      ).then(
        () => true,
        () => false,
      );
    }

    _tick(item) {
      if (this._ticking.has(item.id)) return;
      this._ticking.add(item.id);
      this._failed = false;
      this._drawRows();
      this._service("update_item", {
        item: item.id,
        status: item.done ? "needs_action" : "completed",
      }).then((ok) => {
        this._ticking.delete(item.id);
        // Home Assistant's own message is under the top layer: shopping
        // mode says it itself.
        this._failed = !ok;
        this._drawRows();
      });
    }

    _remove(item) {
      const pending = this._pending.get(item.id);
      if (pending) {
        clearTimeout(pending.timer);
        this._pending.delete(item.id);
      }
      this._ticking.add(item.id);
      this._drawRows();
      this._service("remove_item", { item: [item.id] }).then(() => {
        this._ticking.delete(item.id);
        this._drawRows();
      });
    }

    _shown(item) {
      const pending = this._pending.get(item.id);
      return pending ? pending.amount : item.amount;
    }

    _step(item, direction) {
      const next = nextAmount(this._shown(item), item.by_weight, direction);
      if (next === null) {
        this._remove(item);
        return;
      }
      const pending = this._pending.get(item.id) || { sending: 0 };
      clearTimeout(pending.timer);
      pending.amount = next;
      pending.timer = setTimeout(() => {
        pending.timer = null;
        this._sendAmount(item.id);
      }, AMOUNT_WAIT);
      this._pending.set(item.id, pending);
      this._drawRows();
    }

    _sendAmount(id) {
      const pending = this._pending.get(id);
      if (!pending) return;
      const sent = pending.amount;
      pending.sending += 1;
      this._send("adifli/amount", { item_id: id, amount: sent })
        .catch((error) => {
          if (this.isConnected) this._say(error);
        })
        .then(() => {
          pending.sending -= 1;
          // Tapped again meanwhile: that amount is still on its way.
          if (pending.timer || pending.sending) return;
          if (this._pending.get(id) === pending) this._pending.delete(id);
          // From the last view: after a failure no new one arrives.
          this._drawRows();
        });
    }

    // Every keystroke: the products follow a moment after the typing stops.
    _typed() {
      clearTimeout(this._typing);
      const text = this._input.value.trim();
      this._drawRegulars();
      if (!text) {
        // An emptied field ends the search, and a pick with it.
        if (this._results !== null || this._searching || this._picking) {
          this._close();
        }
        return;
      }
      this._words = text;
      if (this._typedLabel) {
        this._typedLabel.textContent = this._t("as_typed", { text });
      }
      if (text.length < SEARCH_MIN) {
        this._search(text);
        return;
      }
      this._typing = setTimeout(() => this._search(text, true), TYPING_WAIT);
    }

    // `quiet`: asked by the typing, not by Enter; a failure is not announced.
    _search(text, quiet = false) {
      clearTimeout(this._typing);
      if (!text) return;
      if (
        text === this._searched &&
        !this._short &&
        (this._searching || this._results !== null)
      ) {
        // Enter on words the typing already searched: no second search,
        // but a failure of the one on its way is now said aloud.
        if (!quiet) this._quiet = false;
        return;
      }
      const serial = ++this._serial;
      this._words = text;
      if (text.length < SEARCH_MIN) {
        // Too short for the catalog ("תה"): it can still go on as typed.
        this._searching = false;
        this._searched = text;
        this._short = true;
        this._results = [];
        this._drawResults();
        return;
      }
      this._short = false;
      this._searching = true;
      this._searched = text;
      this._quiet = quiet;
      this._drawResults();
      this._send("adifli/search", { text }).then(
        (answer) => {
          if (serial !== this._serial) return;
          this._searching = false;
          this._results = answer.products;
          this._drawResults();
        },
        (error) => {
          if (serial !== this._serial) return;
          this._searching = false;
          this._searched = "";
          // Products of older words are not offered under the new ones.
          this._results = null;
          if (!this._quiet) this._say(error);
          this._drawResults();
        },
      );
    }

    _close() {
      clearTimeout(this._typing);
      this._serial += 1;
      this._searching = false;
      this._results = null;
      this._searched = "";
      this._words = "";
      this._picking = null;
      if (this._input) this._input.value = "";
      this._drawResults();
      this._drawRows();
    }

    // A free-text item gets its product: the search opens with its name.
    _pick(item) {
      this._close();
      this._picking = item;
      this._input.value = item.name;
      this._search(item.name.trim());
      this._drawRows();
      this._input.focus();
    }

    _add(product) {
      if (this._adding || product.on_list) return;
      this._adding = product.id;
      const serial = this._serial;
      this._drawResults();
      this._send("adifli/add", {
        product_id: product.id,
        ...(this._picking ? { replaces: this._picking.id } : {}),
      }).then(
        () => {
          this._adding = null;
          // A search started meanwhile stays, as a plain search: the pick
          // is done.
          if (serial === this._serial) {
            this._close();
          } else {
            this._picking = null;
            this._drawResults();
            this._drawRows();
          }
        },
        (error) => {
          this._adding = null;
          this._say(error);
          this._drawResults();
        },
      );
    }

    _addTyped() {
      if (this._adding) return;
      this._adding = "typed";
      const serial = this._serial;
      this._drawResults();
      this._hass
        .callService(
          "todo",
          "add_item",
          { item: this._words },
          { entity_id: this._config.entity },
        )
        .then(
          () => {
            this._adding = null;
            if (serial === this._serial) this._close();
            else this._drawResults();
          },
          () => {
            this._adding = null;
            this._drawResults();
          },
        );
    }

    // ---- drawing ----

    _build() {
      const root = this.shadowRoot;
      this._title = el("div", { class: "title" });
      this._sum = el("div", { class: "sum" });
      this._chips = el("div", { class: "chips" });
      this._input = el("input", {
        type: "search",
        enterkeyhint: "search",
        autocomplete: "off",
        maxlength: 120,
        oninput: () => this._typed(),
      });
      this._closer = el(
        "button",
        { type: "button", class: "round", onclick: () => this._close() },
        icon("mdi:close"),
      );
      this._searcher = el("button", { type: "submit", class: "round" }, icon("mdi:magnify"));
      this._form = el(
        "form",
        {
          role: "search",
          onsubmit: (event) => {
            event.preventDefault();
            this._search(this._input.value.trim());
          },
        },
        this._input,
        this._closer,
        this._searcher,
      );
      this._resultsBox = el("div", { class: "results" });
      this._regulars = el("div", { class: "chips regulars", role: "group" });
      this._rows = el("div", { class: "rows" });
      this._bought = el("div", { class: "bought" });
      this._note = el("div", { class: "note" });
      // Built once: a view that arrives while it is open redraws its rows in
      // place. A native modal dialog is in the browser's top layer, so
      // nothing around the card can clip it or sit above it.
      this._branchesTitle = el("div", { class: "title" });
      this._branchesClose = el(
        "button",
        { type: "button", class: "round", onclick: () => this._branches.close() },
        icon("mdi:close"),
      );
      this._branchRows = el("div", { class: "sheetrows" });
      this._branches = el(
        "dialog",
        {
          class: "sheet",
          // A tap on the dimmed page around it closes it.
          onclick: (event) => {
            if (event.target === this._branches) this._branches.close();
          },
          // The keyboard goes back to the chip that opened it.
          onclose: () => {
            const chip = this.shadowRoot.querySelector('[data-key="branches"]');
            if (chip && this.isConnected) chip.focus();
          },
        },
        el("div", { class: "bar" }, this._branchesTitle, this._branchesClose),
        this._branchRows,
      );
      this._shopper = el(
        "button",
        {
          type: "button",
          class: "round shopper",
          "data-key": "shop",
          "aria-haspopup": "dialog",
          onclick: () => this._openShop(),
        },
        icon("mdi:cart-outline"),
      );
      // Said aloud when a ticked row leaves.
      this._shopCount = el("div", { class: "count", "aria-live": "polite" });
      this._shopTotal = el("div", { class: "sum" });
      this._shopClose = el(
        "button",
        { type: "button", class: "round", onclick: () => this._shop.close() },
        icon("mdi:close"),
      );
      this._shopFailed = el("div", { class: "failed", role: "alert" });
      this._shopRows = el("div", { class: "shoprows" });
      this._shopNote = el("div", { class: "note" });
      this._shop = el(
        "dialog",
        {
          class: "shop",
          onclose: () => {
            this._awake(false);
            if (this.isConnected && !this._shopper.hidden) this._shopper.focus();
          },
        },
        el("div", { class: "bar" }, this._shopCount, this._shopTotal, this._shopClose),
        this._shopFailed,
        this._shopRows,
        this._shopNote,
      );
      this._card = el(
        "ha-card",
        {},
        el(
          "div",
          { class: "head" },
          this._title,
          el("div", { class: "end" }, this._sum, this._shopper),
        ),
        this._chips,
        this._form,
        this._regulars,
        this._resultsBox,
        this._rows,
        this._bought,
        this._note,
        this._branches,
        this._shop,
      );
      root.append(el("style", { text: STYLE }), this._card);
    }

    _draw() {
      if (!this._hass || !this._config) return;
      if (!this._card) this._build();
      this._card.dir = this._direction();
      this._card.style.setProperty(
        "--said",
        RTL.includes(this._language) ? "rtl" : "ltr",
      );
      this._branchesTitle.textContent = this._t("branches");
      this._branchesClose.setAttribute("aria-label", this._t("close"));
      this._shopClose.setAttribute("aria-label", this._t("close"));
      this._shopper.setAttribute("aria-label", this._t("shop"));
      this._shop.setAttribute("aria-label", this._t("shop"));
      this._regulars.setAttribute("aria-label", this._t("often"));
      this._input.placeholder = this._t("search");
      this._input.setAttribute("aria-label", this._t("search"));
      this._searcher.setAttribute("aria-label", this._t("search"));
      this._closer.setAttribute("aria-label", this._t("close"));
      // The chips are built again: the keyboard stays where it was.
      const active = this.shadowRoot.activeElement;
      const focused = active && this._chips.contains(active) && active.dataset.key;
      this._drawHead();
      if (focused) {
        const again = this._chips.querySelector(`[data-key="${CSS.escape(focused)}"]`);
        if (again) again.focus();
      }
      this._drawResults();
      this._drawRows();
    }

    _drawHead() {
      const view = this._view;
      this._title.textContent = this._name();
      this._sum.replaceChildren();
      this._chips.replaceChildren();
      // Also with no view: a list that is gone has no branches to show.
      this._drawBranches();
      this._shopper.hidden = !(view && view.items.some((item) => !item.done));
      if (!view) return;
      if (view.total !== null) {
        this._sum.append(
          money(view.total, "total"),
          el("span", { text: view.branch || "" }),
        );
      }
      // A chip opens the same basket at the nearby branches.
      const comparable = (view.branches || []).length > 1;
      if (view.cheaper) {
        this._chips.append(
          el(comparable ? "button" : "span", {
            type: comparable ? "button" : undefined,
            class: "chip good",
            "data-key": "branches",
            "aria-haspopup": comparable ? "dialog" : undefined,
            onclick: comparable ? () => this._openBranches() : undefined,
            text: this._t("less_at", {
              amount: `⁦₪${view.cheaper.saving}⁩`,
              chain: view.cheaper.chain,
            }),
          }),
        );
      } else if (comparable) {
        // My Branch is the cheapest: the others are still one tap away.
        this._chips.append(
          el("button", {
            type: "button",
            class: "chip plain",
            "data-key": "branches",
            "aria-haspopup": "dialog",
            onclick: () => this._openBranches(),
            text: this._t("branches"),
          }),
        );
      }
      if (view.total !== null && view.priced < view.of) {
        this._chips.append(
          el("span", {
            class: "chip plain",
            text: this._t("priced", { priced: view.priced, of: view.of }),
          }),
        );
      }
    }

    // Right to left by the setting; on auto, by Home Assistant's language or
    // by the first letter of the list's name (an English Home Assistant
    // with a Hebrew list).
    _direction() {
      const wanted = this._config.direction;
      if (wanted === "ltr" || wanted === "rtl") return wanted;
      if (RTL.includes(this._language)) return "rtl";
      // By the name the title shows, so it is right before the first view.
      const first = this._name().match(/\p{L}/u);
      return first && /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]/.test(first[0])
        ? "rtl"
        : "ltr";
    }

    // The list's name: from Adifli, else as Home Assistant knows the entity.
    _name() {
      const state = this._hass && this._hass.states[this._config.entity];
      return (
        (this._view && this._view.name) ||
        (state && state.attributes.friendly_name) ||
        this._config.entity ||
        ""
      );
    }

    // Shopping mode: the items to buy by aisle, each row one tick target.
    _openShop() {
      this._failed = false;
      if (!this._shop.open) this._shop.showModal();
      this._drawShop();
      this._awake(true);
    }

    // The screen stays on where the browser can keep it on (https); a
    // refusal is silent.
    _awake(on) {
      if (!this._onVisible) {
        this._onVisible = () => {
          if (document.visibilityState === "visible") this._awake(true);
        };
      }
      document.removeEventListener("visibilitychange", this._onVisible);
      if (!on) {
        if (this._lock) this._lock.release().catch(() => {});
        this._lock = null;
        return;
      }
      document.addEventListener("visibilitychange", this._onVisible);
      if (!navigator.wakeLock || this._lock) return;
      navigator.wakeLock.request("screen").then(
        (lock) => {
          if (!this._shop.open || this._lock) {
            lock.release().catch(() => {});
            return;
          }
          this._lock = lock;
          lock.addEventListener("release", () => {
            if (this._lock === lock) this._lock = null;
          });
        },
        () => {},
      );
    }

    _drawShop() {
      const view = this._view;
      const items = (view && view.items) || [];
      if (!view && this._shop.open) this._shop.close();
      // Closed, it is drawn when it opens.
      if (!this._shop.open) return;
      const toBuy = items.filter((item) => !item.done);
      this._shopCount.textContent = this._t("done_of", {
        done: items.length - toBuy.length,
        all: items.length,
      });
      this._shopTotal.replaceChildren(
        view && view.total !== null ? money(view.total, "total") : "",
      );
      this._shopFailed.textContent = this._failed ? this._t("failed") : "";
      this._shopNote.textContent = toBuy.length ? "" : this._t("all_done");
      // The keyboard stays on its item; when that row left (it was ticked),
      // the row now in its place takes it.
      const rows = [...this._shopRows.querySelectorAll(".shoprow")];
      const active = this.shadowRoot.activeElement;
      const at = rows.indexOf(active);
      const held = at >= 0 ? active.dataset.shop : null;
      const order = (view && view.aisles) || [];
      const aisles = new Map(order.map((aisle) => [aisle, []]));
      for (const item of toBuy) {
        // An aisle this card has no words for (a newer Python side) is
        // "other"; a view with no aisles has no headings.
        const known =
          item.aisle === undefined || TEXTS.en[`aisle_${item.aisle}`];
        const aisle = known ? item.aisle : "other";
        if (!aisles.has(aisle)) aisles.set(aisle, []);
        aisles.get(aisle).push(item);
      }
      const drawn = [];
      for (const [aisle, group] of aisles) {
        if (!group.length) continue;
        if (aisle) {
          drawn.push(
            el("div", {
              class: "aisle",
              role: "heading",
              "aria-level": "2",
              text: this._t(`aisle_${aisle}`),
            }),
          );
        }
        for (const item of group) drawn.push(this._shopRow(item));
      }
      this._shopRows.replaceChildren(...drawn);
      if (at >= 0) {
        const again = [...this._shopRows.querySelectorAll(".shoprow")];
        (
          again.find((row) => row.dataset.shop === held) ||
          again[Math.min(at, again.length - 1)] ||
          this._shopClose
        ).focus();
      }
    }

    _shopRow(item) {
      const busy = this._ticking.has(item.id);
      const shown = this._shown(item);
      const amount = item.by_weight
        ? `${shown} ${this._t("kg")}`
        : shown > 1
          ? `× ${shown}`
          : "";
      return el(
        "button",
        {
          type: "button",
          class: `shoprow${busy ? " busy" : ""}`,
          role: "checkbox",
          "aria-checked": "false",
          "aria-disabled": busy ? "true" : undefined,
          "data-shop": item.id,
          onclick: () => this._tick(item),
        },
        this._picture(item.image),
        el(
          "div",
          { class: "what" },
          el("div", { class: "name", text: item.name }),
          amount ? el("div", { class: "sub n", text: amount }) : null,
        ),
        item.total !== null ? money(item.total, "price") : null,
        el("span", { class: "tick" }, icon("mdi:circle-outline")),
      );
    }

    _openBranches() {
      this._drawBranches();
      if (!this._branches.open) this._branches.showModal();
    }

    _drawBranches() {
      const branches = (this._view && this._view.branches) || [];
      if (branches.length < 2 && this._branches.open) this._branches.close();
      this._branchRows.replaceChildren(
        ...branches.map((branch) =>
          el(
            "div",
            { class: `row${branch.mine ? " mine" : ""}` },
            el(
              "div",
              { class: "what" },
              el("div", { class: "name", text: branch.chain }),
              el("div", { class: "sub", text: branch.branch }),
              branch.mine
                ? el("span", { class: "chip plain", text: this._t("mine") })
                : null,
              branch.priced < branch.of
                ? el("span", {
                    class: "chip plain",
                    text: this._t("items_of", {
                      priced: branch.priced,
                      of: branch.of,
                    }),
                  })
                : null,
            ),
            money(branch.total, "price"),
          ),
        ),
      );
    }

    // One tap: the product picked before for these words takes the item's
    // place.
    _useRemembered(item) {
      if (this._ticking.has(item.id)) return;
      this._ticking.add(item.id);
      this._drawRows();
      this._send("adifli/add", {
        product_id: item.remembered.id,
        replaces: item.id,
      })
        .catch((error) => this._say(error))
        .then(() => {
          this._ticking.delete(item.id);
          this._drawRows();
        });
    }

    _picture(url) {
      if (typeof url !== "string" || !url.startsWith("https://")) {
        return el("div", { class: "pic none" }, icon("mdi:basket-outline"));
      }
      const box = el("div", { class: "pic" });
      box.append(
        el("img", {
          src: url,
          alt: "",
          loading: "lazy",
          referrerpolicy: "no-referrer",
          width: 48,
          height: 48,
          onerror: () => {
            box.classList.add("none");
            box.replaceChildren(icon("mdi:basket-outline"));
          },
        }),
      );
      return box;
    }

    // What is bought often and is not on the list: one tap adds it. Shown
    // while nothing is typed and no search is open.
    _drawRegulars() {
      const view = this._view;
      const quiet =
        !this._input.value.trim() &&
        !this._searching &&
        this._results === null &&
        !this._picking;
      const regulars = (quiet && view && view.regulars) || [];
      const key = (regular) => `often:${regular.id || regular.name}`;
      const held =
        this.shadowRoot.activeElement &&
        this._regulars.contains(this.shadowRoot.activeElement) &&
        this.shadowRoot.activeElement.dataset.key;
      // Only someone on the keyboard is moved to the field: after a tap it
      // would open the phone's keyboard.
      const keys = held && this._byKeys(this.shadowRoot.activeElement);
      this._regulars.replaceChildren(
        ...regulars.map((regular) =>
          el("button", {
            type: "button",
            class: `chip often${this._adding === key(regular) ? " busy" : ""}`,
            "data-key": key(regular),
            "aria-disabled": this._adding ? "true" : undefined,
            onclick: () => this._addRegular(regular, key(regular)),
            text: regular.name,
          }),
        ),
      );
      if (held) {
        // The chosen chip is on the list now and left: the keyboard's
        // focus goes to the search field, not to the page.
        const again = [...this._regulars.children].find(
          (chip) => chip.dataset.key === held,
        );
        if (again) again.focus();
        else if (keys) this._input.focus();
      }
    }

    // Whether the element has the focus by the keyboard, not by a tap.
    _byKeys(element) {
      return element.matches(":focus-visible");
    }

    _addRegular(regular, key) {
      if (this._adding) return;
      this._adding = key;
      const entity = this._config.entity;
      this._drawRegulars();
      // A product goes in as a search's would; words as they were written.
      const sent = regular.id
        ? this._send("adifli/add", { product_id: regular.id }).catch((error) =>
            this._say(error),
          )
        : this._service("add_item", { item: regular.name });
      sent.then(() => {
        // Another list was set meanwhile: its own add is not ended by this.
        if (entity !== this._config.entity) return;
        this._adding = null;
        this._drawResults();
      });
    }

    _drawResults() {
      if (!this._card) return;
      this._drawRegulars();
      // A pick stays open, with what it is for, until it is closed.
      const open =
        this._searching || this._results !== null || Boolean(this._picking);
      this._closer.hidden = !open;
      const box = this._resultsBox;
      if (!open) {
        box.replaceChildren();
        return;
      }
      this._typedLabel = null;
      // While newer words are searched, the products found so far stay.
      box.classList.toggle("loading", this._searching);
      if (this._searching && this._results === null) {
        box.replaceChildren(
          el("div", { class: "result muted", text: this._t("searching") }),
        );
        return;
      }
      const picking = this._picking;
      const busy = Boolean(this._adding);
      // Products that read the same (the chains' feeds cut names short) are
      // told apart by the barcode printed on the package.
      const said = (product) =>
        [product.name, product.brand, product.size].join("\n");
      const times = new Map();
      for (const product of this._results || []) {
        times.set(said(product), (times.get(said(product)) || 0) + 1);
      }
      const barcode = (product) => {
        const digits = /^gtin:(\d+):/.exec(product.id);
        return times.get(said(product)) > 1 && digits ? digits[1] : null;
      };
      const rows = (this._results || []).map((product) =>
        el(
          "button",
          {
            type: "button",
            class: `result${this._adding === product.id ? " busy" : ""}`,
            // Not while newer words are searched: these are the old ones'.
            disabled: busy || product.on_list || this._searching,
            "data-product": product.id,
            onclick: () => this._add(product),
          },
          this._picture(product.image),
          el(
            "div",
            { class: "what" },
            el("div", { class: "name", text: product.name }),
            el("div", {
              class: "sub",
              text: [product.brand, product.size, barcode(product)]
                .filter(Boolean)
                .join(" · "),
            }),
          ),
          el(
            "span",
            {
              class: "round",
              role: "img",
              "aria-label": product.on_list ? this._t("on_list") : undefined,
            },
            icon(product.on_list ? "mdi:check" : "mdi:plus"),
          ),
        ),
      );
      if (!rows.length && !this._searching && this._results !== null) {
        // Too short to search: for a pick that is all there is to say.
        const say = !this._short ? "nothing" : picking ? "more_letters" : null;
        if (say) rows.push(el("div", { class: "result muted", text: this._t(say) }));
      }
      if (picking) {
        // The item keeps its words already: only a product is asked for.
        rows.unshift(
          el("div", {
            class: "result muted for",
            text: this._t("pick", { name: picking.name }),
          }),
        );
      } else {
        this._typedLabel = el("div", {
          class: "what",
          text: this._t("as_typed", { text: this._words }),
        });
        rows.push(
          el(
            "button",
            {
              type: "button",
              class: `result typed${this._adding === "typed" ? " busy" : ""}`,
              disabled: busy,
              onclick: () => this._addTyped(),
            },
            el("div", { class: "pic none" }, icon("mdi:pencil-outline")),
            this._typedLabel,
          ),
        );
      }
      box.replaceChildren(...rows);
    }

    _row(item) {
      const busy = this._ticking.has(item.id);
      const shown = this._shown(item);
      const check = el(
        "button",
        {
          type: "button",
          class: "round check",
          role: "checkbox",
          "aria-checked": String(item.done),
          "aria-label": item.name,
          "data-key": `check:${item.id}`,
          // Not `disabled`: the keyboard's focus stays on it.
          "aria-disabled": busy ? "true" : undefined,
          onclick: () => this._tick(item),
        },
        icon(item.done ? "mdi:check-circle" : "mdi:circle-outline"),
      );
      const what = el(
        "div",
        { class: "what" },
        el("div", { class: "name", text: item.name }),
        !item.done && item.promotion
          ? el("span", { class: "chip", text: item.promotion })
          : null,
        item.cheaper
          ? el("div", {
              class: "sub elsewhere",
              // Cheaper there by so much; or, not sold at My Branch, what
              // it costs there.
              text: this._t(item.cheaper.difference ? "less_at" : "at", {
                amount: `⁦₪${item.cheaper.difference || item.cheaper.price}⁩`,
                chain: item.cheaper.chain,
              }),
            })
          : null,
        item.remembered
          ? el("button", {
              type: "button",
              class: "chip use",
              "data-key": `use:${item.id}`,
              "aria-label": this._t("use", {
                product: item.remembered.name,
                name: item.name,
              }),
              "aria-disabled": busy ? "true" : undefined,
              onclick: () => this._useRemembered(item),
              text: item.remembered.name,
            })
          : null,
      );
      const row = el(
        "div",
        {
          class: `row${item.done ? " done" : ""}${busy ? " busy" : ""}`,
          "data-item": item.id,
        },
        check,
        item.product || item.done
          ? this._picture(item.image)
          : el(
              "button",
              {
                type: "button",
                class: `pic none pick${
                  this._picking && this._picking.id === item.id ? " on" : ""
                }`,
                "aria-label": this._t("pick", { name: item.name }),
                "data-key": `pick:${item.id}`,
                onclick: () => this._pick(item),
              },
              icon("mdi:image-search-outline"),
            ),
        what,
      );
      if (item.done) return row;
      const removes = nextAmount(shown, item.by_weight, -1) === null;
      const side = el(
        "div",
        { class: "side" },
        item.total !== null ? money(item.total, "price") : null,
        el(
          "div",
          { class: "amount" },
          el(
            "button",
            {
              type: "button",
              class: "round less",
              "aria-label": this._t(removes ? "remove" : "less"),
              "data-key": `less:${item.id}`,
              disabled: busy,
              onclick: () => this._step(item, -1),
            },
            icon(removes ? "mdi:trash-can-outline" : "mdi:minus"),
          ),
          el("span", {
            class: "n",
            text: item.by_weight ? `${shown} ${this._t("kg")}` : String(shown),
          }),
          el(
            "button",
            {
              type: "button",
              class: "round more",
              "aria-label": this._t("more"),
              "data-key": `more:${item.id}`,
              disabled: busy || nextAmount(shown, item.by_weight, 1) === shown,
              onclick: () => this._step(item, 1),
            },
            icon("mdi:plus"),
          ),
        ),
      );
      row.append(side);
      return row;
    }

    _drawRows() {
      if (!this._card) return;
      this._drawShop();
      const focused =
        this.shadowRoot.activeElement && this.shadowRoot.activeElement.dataset.key;
      const view = this._view;
      const items = (view && view.items) || [];
      const toBuy = items.filter((item) => !item.done);
      const done = items.filter((item) => item.done);
      this._rows.replaceChildren(...toBuy.map((item) => this._row(item)));
      this._bought.replaceChildren();
      if (done.length) {
        this._bought.append(
          el(
            "div",
            { class: "fold" },
            el(
              "button",
              {
                type: "button",
                class: "open",
                "aria-expanded": String(this._open),
                "data-key": "fold",
                onclick: () => {
                  this._open = !this._open;
                  this._drawRows();
                },
              },
              icon(this._open ? "mdi:chevron-up" : "mdi:chevron-down"),
              el("span", { text: this._t("bought", { count: done.length }) }),
            ),
            this._open
              ? el("button", {
                  type: "button",
                  class: "clear",
                  "data-key": "clear",
                  text: this._t("clear"),
                  onclick: () => this._service("remove_completed_items", {}),
                })
              : null,
          ),
        );
        if (this._open) {
          this._bought.append(
            el("div", { class: "boughtrows" }, ...done.map((item) => this._row(item))),
          );
        }
      }
      const off = view === null || this._lost || !this._isAvailable();
      this._note.textContent = off
        ? this._t("off")
        : view && !items.length
          ? this._t("empty")
          : "";
      this._form.hidden = view === null || view === undefined;
      if (focused) {
        const again = this.shadowRoot.querySelector(`[data-key="${CSS.escape(focused)}"]`);
        if (again) again.focus();
      }
    }
  }

  AdifliListCard.texts = TEXTS;
  AdifliListCard.nextAmount = nextAmount;

  if (!customElements.get("adifli-list-card")) {
    customElements.define("adifli-list-card", AdifliListCard);
    window.customCards = window.customCards || [];
    window.customCards.push({
      type: "adifli-list-card",
      name: "Adifli list",
      description: "A shopping list with pictures, prices and search.",
      preview: false,
    });
  }
})();
