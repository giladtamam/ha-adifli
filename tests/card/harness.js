// Runs in the page: draws the card for a screenshot (?shot=he-dark-0-360: language, theme, results open, width), or
// asserts its behaviour and writes PASS or FAIL into #result.
const ENTITY = "todo.weekly";
const OTHER = "todo.party";
const PICTURE =
  "https://api.adifli.co.il/mobile-api/v1/catalog/product-images/07290000074153/cc49267f33884012-thumb.jpg";

const VIEW = {
  name: "קניות לשבוע",
  branch: "אושר עד",
  total: "124.50",
  priced: 3,
  of: 4,
  cheaper: { chain: "רמי לוי", saving: "3.20" },
  items: [
    { id: "a", name: "חלב תנובה 3% 1 ליטר", done: false, amount: 2, by_weight: false,
      product: true, image: PICTURE, total: "13.00", promotion: "2 ב-10 ₪" },
    { id: "b", name: "עגבניות", done: false, amount: 1.5, by_weight: true,
      product: true, image: null, total: "11.85", promotion: null },
    { id: "c", name: "נייר אפייה", done: false, amount: 1, by_weight: false,
      product: false, image: null, total: null, promotion: null },
    { id: "d", name: "קפה נמס 200 גרם", done: true, amount: 1, by_weight: false,
      product: true, image: null, total: null, promotion: null },
  ],
};
// As the integration sends it: every item with its aisle, in walking order.
const SHOP_VIEW = {
  ...VIEW,
  aisles: ["produce", "bakery", "dairy", "meat", "pantry", "snacks", "drinks", "frozen", "household", "care", "other"],
  items: VIEW.items.map((item, at) => ({
    ...item,
    aisle: ["dairy", "produce", "household", "pantry"][at],
  })),
};
const PRODUCTS = [
  { id: "p1", name: "קוטג' 5% 250 גרם", brand: "תנובה", size: "250 גרם", image: PICTURE,
    by_weight: false, on_list: false },
  { id: "p2", name: "קוטג' 9%", brand: "טרה", size: null, image: null,
    by_weight: false, on_list: true },
];

// Passed to mount() for a card that got no view yet.
const NO_VIEW = false;
const copy = (value) => JSON.parse(JSON.stringify(value));
const wait = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));

function fakeHass(language = "en") {
  const listeners = { ready: new Set() };
  const hass = {
    language,
    states: {
      [ENTITY]: { state: "3", attributes: { friendly_name: "Weekly" } },
      [OTHER]: { state: "0", attributes: { friendly_name: "Party" } },
    },
    entities: { [ENTITY]: { platform: "adifli" }, "todo.other": { platform: "local_todo" } },
    subscriptions: [],
    sent: [],
    services: [],
    toasts: [],
    answers: {}, // by message type: a function giving the answer or throwing
    loadBackendTranslation: () => Promise.resolve(),
    localize: (key) => (key.endsWith("slow_down.message") ? "Slow down (localized)" : ""),
    callService: (domain, service, data, target) => {
      hass.services.push({ domain, service, data, target });
      if (hass.failService) return Promise.reject(new Error("no connection"));
      return Promise.resolve();
    },
    connection: {
      addEventListener: (type, fn) => listeners[type].add(fn),
      removeEventListener: (type, fn) => listeners[type].delete(fn),
      fire: (type) => [...listeners[type]].forEach((fn) => fn()),
      subscribeMessage: (callback, message, options) => {
        const sub = { callback, message, options, unsubscribed: false };
        hass.subscriptions.push(sub);
        if (hass.refuseSubscribe) return Promise.reject({ code: "home_assistant_error" });
        const answer = hass.slowSubscribe ? wait(50) : Promise.resolve();
        return answer.then(() => () => {
          sub.unsubscribed = true;
          return Promise.resolve();
        });
      },
      sendMessagePromise: (message) => {
        hass.sent.push(message);
        const answer = hass.answers[message.type];
        return new Promise((resolve, reject) => {
          Promise.resolve()
            .then(() => (answer ? answer(message) : null))
            .then(resolve, reject);
        });
      },
    },
  };
  return hass;
}

async function mount(hass, view = VIEW) {
  const card = document.createElement("adifli-list-card");
  card.setConfig({ entity: ENTITY });
  card.hass = hass;
  card.addEventListener("hass-notification", (event) =>
    hass.toasts.push(event.detail.message),
  );
  document.getElementById("stage").replaceChildren(card);
  await wait();
  if (view !== NO_VIEW && hass.subscriptions.length) {
    hass.subscriptions.at(-1).callback({ view: copy(view) });
  }
  return card;
}

const $ = (node, selector) => (node.shadowRoot || node).querySelector(selector);
const $$ = (node, selector) => [...(node.shadowRoot || node).querySelectorAll(selector)];
const row = (card, id) => $(card, `[data-item="${id}"]`);
const sentOf = (hass, type) => hass.sent.filter((message) => message.type === type);

function check(condition, what) {
  if (!condition) throw new Error(what);
}

async function search(card, text) {
  $(card, "input").value = text;
  $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
  await wait();
}

const TESTS = {
  async "the rows, the total and the chips come from the view"() {
    const card = await mount(fakeHass());
    check($(card, ".title").textContent === "קניות לשבוע", "title");
    check($(card, ".total").textContent === "₪124.50", "total");
    check($(card, ".sum").textContent.includes("אושר עד"), "branch");
    const chips = $$(card, ".chips .chip").map((chip) => chip.textContent);
    check(chips[0].includes("3.20") && chips[0].includes("רמי לוי"), "cheaper chip");
    check(chips[1] === "3 of 4 priced", "priced chip");
    check($$(card, ".rows .row").length === 3, "three rows to buy");
    check($(row(card, "a"), ".price").textContent === "₪13.00", "row price");
    check($(row(card, "a"), ".chip").textContent === "2 ב-10 ₪", "promotion");
    check($(row(card, "a"), "img").getAttribute("src") === PICTURE, "picture");
    check($(row(card, "b"), ".n").textContent === "1.5 kg", "weight");
    check(!$(row(card, "c"), ".price") && $(row(card, "c"), ".pic.none"), "free text");
    check($(card, ".fold .open").textContent.includes("Bought (1)"), "bought line");
    check(!row(card, "d"), "bought rows are folded");
    check($(row(card, "a"), "img").getAttribute("referrerpolicy") === "no-referrer", "referrer");
    check($(row(card, "a"), ".check").getAttribute("aria-label") === VIEW.items[0].name, "label");
    check($(row(card, "a"), ".more").getAttribute("aria-label") === "More", "more label");
    check($(row(card, "a"), ".less").getAttribute("aria-label") === "Less", "less label");
    check($(row(card, "c"), ".less").getAttribute("aria-label") === "Remove", "bin label");
  },

  async "a tick, an untick, the bin and clear call the to-do services with the item's id"() {
    const hass = fakeHass();
    const card = await mount(hass);
    $(row(card, "a"), ".check").click();
    $(row(card, "c"), ".less").click(); // amount 1: the bin
    $(card, ".fold .open").click();
    $(row(card, "d"), ".check").click();
    $(card, ".fold .clear").click();
    await wait();
    const calls = hass.services.map((call) => [call.service, call.data, call.target]);
    check(
      JSON.stringify(calls) ===
        JSON.stringify([
          ["update_item", { item: "a", status: "completed" }, { entity_id: ENTITY }],
          ["remove_item", { item: ["c"] }, { entity_id: ENTITY }],
          ["update_item", { item: "d", status: "needs_action" }, { entity_id: ENTITY }],
          ["remove_completed_items", {}, { entity_id: ENTITY }],
        ]),
      JSON.stringify(calls),
    );
    check(!hass.sent.length, "no amount was sent for the bin");
  },

  async "three quick taps send one amount, and a view meanwhile does not change it"() {
    const hass = fakeHass();
    const card = await mount(hass);
    for (let tap = 0; tap < 3; tap += 1) $(row(card, "a"), ".more").click();
    check($(row(card, "a"), ".n").textContent === "5", "shown at once");
    hass.subscriptions[0].callback({ view: copy(VIEW) }); // still amount 2
    check($(row(card, "a"), ".n").textContent === "5", "the pending amount wins");
    check(!sentOf(hass, "adifli/amount").length, "nothing sent before the wait");
    await wait(700);
    const sent = sentOf(hass, "adifli/amount");
    check(sent.length === 1 && sent[0].amount === 5 && sent[0].item_id === "a", "one send");
    check(sent[0].entity_id === ENTITY, "for the entity");
  },

  async "a weight steps by half a kilo"() {
    const hass = fakeHass();
    const card = await mount(hass);
    $(row(card, "b"), ".less").click();
    check($(row(card, "b"), ".n").textContent === "1 kg", "1.5 to 1");
    await wait(700);
    check(sentOf(hass, "adifli/amount")[0].amount === 1, "sent");
  },

  async "an amount Adifli refuses shows the old one again, and says why"() {
    const hass = fakeHass();
    hass.answers["adifli/amount"] = () =>
      Promise.reject({ code: "home_assistant_error", translation_key: "slow_down", message: "raw" });
    const card = await mount(hass);
    $(row(card, "a"), ".more").click();
    await wait(700);
    check($(row(card, "a"), ".n").textContent === "2", "back to the view's amount");
    check(hass.toasts[0] === "Slow down (localized)", `toast: ${hass.toasts[0]}`);
  },

  async "a card taken off the page sends its pending amount and unsubscribes"() {
    const hass = fakeHass();
    const card = await mount(hass);
    $(row(card, "a"), ".more").click();
    card.remove();
    await wait();
    check(sentOf(hass, "adifli/amount")[0].amount === 3, "sent at once");
    check(hass.subscriptions[0].unsubscribed, "unsubscribed");
  },

  async "a card removed before the subscribe answer still unsubscribes"() {
    const hass = fakeHass();
    hass.slowSubscribe = true;
    const card = await mount(hass, NO_VIEW);
    card.remove();
    await wait(80);
    check(hass.subscriptions.length === 1, "one subscription");
    check(hass.subscriptions[0].unsubscribed, "unsubscribed when the answer came");
    hass.subscriptions[0].callback({ view: copy(VIEW) });
    check(!row(card, "a"), "a late view is not drawn");
  },

  async "a new hass object neither subscribes again nor draws"() {
    const hass = fakeHass();
    const card = await mount(hass);
    const before = row(card, "a");
    card.hass = { ...hass };
    card.hass = { ...hass };
    check(hass.subscriptions.length === 1, "one subscription");
    check(row(card, "a") === before, "the row was not drawn again");
    check(hass.subscriptions[0].options.resubscribe === false, "resubscribe is off");
  },

  async "ended and the connection's ready lead to a new subscription"() {
    const hass = fakeHass();
    const card = await mount(hass);
    hass.subscriptions[0].callback({ ended: true });
    check($(card, ".note").textContent === "The list is not available", "says so");
    check(hass.subscriptions.length === 1, "not at once: 5 seconds apart");
    await wait(5100);
    check(hass.subscriptions.length === 2, "subscribed again");
    hass.subscriptions[1].callback({ view: copy(VIEW) });
    check($(card, ".note").textContent === "", "available again");
    await wait(5100);
    hass.connection.fire("ready");
    await wait();
    check(hass.subscriptions.length === 3, "ready subscribes again");
    // The old id belongs to the old connection: nothing is sent about it.
    check(!hass.subscriptions[1].unsubscribed, "the old one is dropped silently");
    hass.subscriptions[1].callback({ view: { ...copy(VIEW), name: "old" } });
    check($(card, ".title").textContent !== "old", "and no longer listened to");
  },

  async "a card off the page stops trying and stops listening for ready"() {
    const hass = fakeHass();
    const card = await mount(hass);
    hass.subscriptions[0].callback({ ended: true }); // a retry is now waiting
    document.getElementById("stage").replaceChildren();
    await wait(5100);
    hass.connection.fire("ready");
    await wait();
    check(hass.subscriptions.length === 1, "no new subscription");
  },

  async "another list starts clean, and a waiting amount goes to the old one"() {
    const hass = fakeHass();
    let late;
    hass.answers["adifli/search"] = () => new Promise((resolve) => (late = resolve));
    const card = await mount(hass);
    $(row(card, "a"), ".more").click();
    await search(card, "קוטג");
    card.setConfig({ entity: OTHER });
    await wait();
    const amounts = sentOf(hass, "adifli/amount");
    check(amounts.length === 1 && amounts[0].entity_id === ENTITY, "sent to the old list");
    check(hass.subscriptions[0].unsubscribed, "the old list is unsubscribed");
    check(hass.subscriptions[1].message.entity_id === OTHER, "the new one subscribed");
    check(!row(card, "a") && $(card, ".title").textContent === "Party", "nothing of the old");
    late({ products: copy(PRODUCTS) });
    await wait(700);
    check(!$$(card, ".results .result").length, "the old list's search is not shown");
    check(sentOf(hass, "adifli/amount").length === 1, "nothing more is sent");
    check($(card, "input").value === "", "the field is empty");
  },

  async "a card with no list chosen yet does not throw"() {
    const hass = fakeHass();
    const card = document.createElement("adifli-list-card");
    card.setConfig({ entity: "" });
    card.hass = hass;
    document.getElementById("stage").replaceChildren(card);
    await wait();
    check($(card, ".note").textContent === "The list is not available", "says so");
    check(!hass.subscriptions.length, "and subscribes to nothing");
  },

  async "the bin drops an amount that was still waiting"() {
    const hass = fakeHass();
    const card = await mount(hass);
    $(row(card, "a"), ".less").click(); // 2 to 1, waiting
    $(row(card, "a"), ".less").click(); // the bin
    await wait(700);
    check(!sentOf(hass, "adifli/amount").length, "no amount for an item that is gone");
    check(hass.services[0].service === "remove_item", "taken off the list");
  },

  async "a tap while an amount is on its way keeps the newer amount"() {
    const hass = fakeHass();
    const answers = [];
    hass.answers["adifli/amount"] = () => new Promise((resolve) => answers.push(resolve));
    const card = await mount(hass);
    $(row(card, "a"), ".more").click();
    await wait(700); // 3 is sent, not answered
    $(row(card, "a"), ".more").click(); // 4 waits
    answers[0]();
    await wait();
    check($(row(card, "a"), ".n").textContent === "4", "the newer amount stays shown");
    await wait(700);
    check(sentOf(hass, "adifli/amount").map((m) => m.amount).join() === "3,4", "both sent");
    answers[1]();
    await wait();
    check($(row(card, "a"), ".n").textContent === "2", "then the view's amount again");
  },

  async "a tick keeps the keyboard on its checkbox"() {
    const hass = fakeHass();
    const card = await mount(hass);
    const box = $(row(card, "a"), ".check");
    box.focus();
    box.click();
    check(card.shadowRoot.activeElement === $(row(card, "a"), ".check"), "focus restored");
    $(row(card, "a"), ".check").click();
    await wait();
    check(hass.services.length === 1, "a second tap while busy does nothing");
  },

  async "closing the results drops the answer still on its way"() {
    const hass = fakeHass();
    let late;
    hass.answers["adifli/search"] = () => new Promise((resolve) => (late = resolve));
    const card = await mount(hass);
    await search(card, "קוטג");
    check($(card, ".results").textContent === "Searching…", "searching");
    $(card, "form .round").click(); // the close button
    late({ products: copy(PRODUCTS) });
    await wait();
    check(!$$(card, ".results .result").length, "nothing shown");
  },

  async "a search started during an add stays open"() {
    const hass = fakeHass();
    let added;
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    hass.answers["adifli/add"] = () => new Promise((resolve) => (added = resolve));
    const card = await mount(hass);
    await search(card, "קוטג");
    $$(card, ".results button.result")[0].click();
    await search(card, "חלב תנובה");
    added();
    await wait();
    check($$(card, ".results button.result").length === 3, "the new results stay");
    check($(card, "input").value === "חלב תנובה", "and the words");
  },

  async "typing searches once, a moment after it stops, and Enter does not search again"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass);
    for (const text of ["קוט", "קוטג", "קוטג'"]) {
      $(card, "input").value = text;
      $(card, "input").dispatchEvent(new Event("input"));
      await wait(100);
    }
    check(!hass.sent.length, "nothing while typing");
    await wait(500);
    const sent = sentOf(hass, "adifli/search");
    check(sent.length === 1 && sent[0].text === "קוטג'", "one search, the last words");
    check($$(card, ".results button.result").length === 3, "the products show");
    $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
    await wait();
    check(sentOf(hass, "adifli/search").length === 1, "Enter on the same words: no search");
  },

  async "typing asks for suggestions, and Enter on them runs the full search once"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = (message) => ({
      products: copy(message.typing ? PRODUCTS.slice(0, 1) : PRODUCTS),
      full: !message.typing,
    });
    const card = await mount(hass);
    $(card, "input").value = "קוטג";
    $(card, "input").dispatchEvent(new Event("input"));
    await wait(600);
    const sent = () => sentOf(hass, "adifli/search");
    check(sent().length === 1 && sent()[0].typing === true, "the typing says it is typing");
    check($$(card, ".results button.result").length === 2, "one suggestion, and as typed");
    $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
    await wait();
    check(sent().length === 2 && !("typing" in sent()[1]), "Enter asks the full search");
    check(sent()[1].text === "קוטג", "for the same words");
    check($$(card, ".results button.result").length === 3, "and shows what it found");
    $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
    await wait();
    check(sent().length === 2, "Enter again: these are the full search's already");
  },

  async "Enter while the suggestions are on their way runs the full search when they arrive"() {
    const hass = fakeHass();
    const answers = [];
    hass.answers["adifli/search"] = () => new Promise((resolve) => answers.push(resolve));
    const card = await mount(hass);
    $(card, "input").value = "קוטג";
    $(card, "input").dispatchEvent(new Event("input"));
    await wait(600);
    $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
    await wait();
    check(sentOf(hass, "adifli/search").length === 1, "not asked twice at once");
    answers[0]({ products: copy(PRODUCTS.slice(0, 1)), full: false });
    await wait();
    const sent = sentOf(hass, "adifli/search");
    check(sent.length === 2 && !("typing" in sent[1]), "the full search follows");
    check($(card, ".results").classList.contains("loading"), "the suggestions wait, dimmed");
    answers[1]({ products: copy(PRODUCTS), full: true });
    await wait(1100);
    check($$(card, ".results button.result").length === 3, "its products show");
    check(sentOf(hass, "adifli/search").length === 2, "and nothing more is asked");
    check(sentOf(hass, "adifli/priced").length === 1, "priced once, when they stayed");
  },

  async "while newer words are searched the old products stay, and the typed row follows"() {
    const hass = fakeHass();
    const answers = [];
    hass.answers["adifli/search"] = () => new Promise((resolve) => answers.push(resolve));
    const card = await mount(hass);
    await search(card, "קוטג");
    answers[0]({ products: copy(PRODUCTS) });
    await wait();
    $(card, "input").value = "קוטג' 5";
    $(card, "input").dispatchEvent(new Event("input"));
    check($(card, ".results .typed").textContent.includes("קוטג' 5"), "typed row follows");
    await wait(600);
    check($(card, ".results").classList.contains("loading"), "marked as loading");
    check($$(card, ".results button.result").length === 3, "old products still there");
    answers[1]({ products: [copy(PRODUCTS[0])] });
    await wait();
    check(!$(card, ".results").classList.contains("loading"), "done");
    check($$(card, ".results button.result").length === 2, "the new products");
  },

  async "a search by typing that fails says nothing, one by Enter does"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => Promise.reject({ message: "no answer" });
    const card = await mount(hass);
    $(card, "input").value = "קוטג";
    $(card, "input").dispatchEvent(new Event("input"));
    await wait(600);
    check(!hass.toasts.length, "quiet");
    await search(card, "קוטג");
    check(hass.toasts.length === 1, "Enter tries again and says why it failed");
  },

  async "a free-text row picks its product: the search opens with its name"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass);
    check(!$(row(card, "a"), ".pick"), "a product row has no pick button");
    const pick = $(row(card, "c"), ".pick");
    check(pick.getAttribute("aria-label").includes("נייר אפייה"), "labelled");
    pick.click();
    await wait();
    check($(card, "input").value === "נייר אפייה", "the name is in the field");
    check(sentOf(hass, "adifli/search")[0].text === "נייר אפייה", "and searched");
    check($(card, ".results .for").textContent.includes("נייר אפייה"), "says what for");
    check(!$(card, ".results .typed"), "no as-typed row: the item is typed already");
    check($(row(card, "c"), ".pick.on"), "the row is marked");
    $$(card, ".results button.result")[0].click();
    await wait();
    const add = sentOf(hass, "adifli/add")[0];
    check(add.product_id === "p1" && add.replaces === "c", "the product takes its place");
    check(!$$(card, ".results .result").length, "closed");
    check(!$(row(card, "c"), ".pick.on"), "no longer marked");
    await search(card, "קוטג");
    $$(card, ".results button.result")[0].click();
    await wait();
    check(!("replaces" in sentOf(hass, "adifli/add")[1]), "the next add is a plain add");
  },

  async "a pick whose search fails stays open, and an emptied field ends it"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => Promise.reject({ message: "no answer" });
    const card = await mount(hass);
    $(row(card, "c"), ".pick").click();
    await wait();
    check($(card, ".results .for"), "still says what the pick is for");
    check(!$(card, "form .round").hidden, "and can be closed");
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    $(card, "input").value = "";
    $(card, "input").dispatchEvent(new Event("input"));
    check(!$(card, ".results .for") && !$(row(card, "c"), ".pick.on"), "the pick ended");
    await search(card, "קוטג");
    $$(card, ".results button.result")[0].click();
    await wait();
    check(!("replaces" in sentOf(hass, "adifli/add")[0]), "a plain add, nothing replaced");
  },

  async "a pick for a name of two letters asks for more letters"() {
    const view = copy(VIEW);
    view.items[2].name = "תה";
    const hass = fakeHass();
    const card = await mount(hass, view);
    $(row(card, "c"), ".pick").click();
    await wait();
    check(!hass.sent.length, "not searched");
    check($(card, ".results").textContent.includes("Type at least 3 letters"), "says so");
    check(!$(card, ".results .typed"), "and offers no as-typed row");
  },

  async "picking another row drops the first pick, and a bought row has no pick button"() {
    const view = copy(VIEW);
    view.items.push({ ...copy(VIEW.items[2]), id: "e", name: "שקיות אשפה" });
    view.items[3].product = false; // bought, and free text
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass, view);
    $(row(card, "c"), ".pick").click();
    await wait();
    $(row(card, "e"), ".pick").click();
    await wait();
    check($(card, "input").value === "שקיות אשפה", "the second name");
    $$(card, ".results button.result")[0].click();
    await wait();
    check(sentOf(hass, "adifli/add")[0].replaces === "e", "the second row is replaced");
    $(card, ".fold .open").click();
    check(!$(row(card, "d"), ".pick"), "no pick on a bought row");
  },

  async "another list ends a pick and the typing's wait"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass);
    $(row(card, "c"), ".pick").click();
    await wait();
    $(card, "input").value = "קוטג' 9";
    $(card, "input").dispatchEvent(new Event("input"));
    card.setConfig({ entity: OTHER });
    await wait(600);
    check(sentOf(hass, "adifli/search").length === 1, "the waiting search is not sent");
    hass.subscriptions.at(-1).callback({ view: copy(VIEW) });
    await search(card, "קוטג");
    $$(card, ".results button.result")[0].click();
    await wait();
    check(!("replaces" in sentOf(hass, "adifli/add")[0]), "no pick is left over");
  },

  async "the typing's wait ends with the close button, with Enter and with the card"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass);
    const type = (text) => {
      $(card, "input").value = text;
      $(card, "input").dispatchEvent(new Event("input"));
    };
    await search(card, "קוטג");
    type("קוטג' 5");
    $(card, "form .round").click(); // close
    await wait(600);
    check(sentOf(hass, "adifli/search").length === 1, "closed: nothing more is searched");
    type("חלב תנובה");
    $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
    await wait(600);
    check(sentOf(hass, "adifli/search").length === 2, "Enter searched at once, and only once");
    type("חלב תנובה 3%");
    document.getElementById("stage").replaceChildren();
    await wait(600);
    check(sentOf(hass, "adifli/search").length === 2, "off the page: nothing more");
  },

  async "short words by typing show at once, and the typed row adds the words now in the field"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass);
    $(card, "input").value = "תה";
    $(card, "input").dispatchEvent(new Event("input"));
    check($(card, ".results .typed"), "the as-typed row is there without a wait");
    await search(card, "קוטג");
    $(card, "input").value = "קוטג' של תנובה";
    $(card, "input").dispatchEvent(new Event("input"));
    $(card, ".results .typed").click();
    await wait();
    check(hass.services[0].data.item === "קוטג' של תנובה", "the words in the field, not the searched ones");
  },

  async "a failed search by typing drops the older products, and Enter meanwhile makes it loud"() {
    const hass = fakeHass();
    const answers = [];
    hass.answers["adifli/search"] = () =>
      new Promise((resolve, reject) => answers.push({ resolve, reject }));
    const card = await mount(hass);
    await search(card, "קוטג");
    answers[0].resolve({ products: copy(PRODUCTS) });
    await wait();
    $(card, "input").value = "חלב תנובה";
    $(card, "input").dispatchEvent(new Event("input"));
    await wait(600);
    check(
      $$(card, ".results button.result:not(.typed)").every((b) => b.disabled),
      "old ones take no tap",
    );
    $(card, "form").dispatchEvent(new Event("submit", { cancelable: true }));
    answers[1].reject({ message: "no answer" });
    await wait();
    check(sentOf(hass, "adifli/search").length === 2, "Enter did not search again");
    check(hass.toasts.length === 1, "but the failure is said");
    check(!$$(card, ".results button.result").length, "the cottage is not offered for milk");
  },

  async "two letters are not searched but can be added as typed"() {
    const hass = fakeHass();
    const card = await mount(hass);
    await search(card, "תה");
    check(!hass.sent.length, "no search");
    const rows = $$(card, ".results .result");
    check(rows.length === 1 && rows[0].classList.contains("typed"), "only the as-typed row");
    rows[0].click();
    await wait();
    check(hass.services[0].data.item === "תה", "added as typed");
  },

  async "a refused subscription is tried again, and not while the entity is unavailable"() {
    const hass = fakeHass();
    hass.refuseSubscribe = true;
    const card = await mount(hass, NO_VIEW);
    check(hass.subscriptions.length === 1, "tried once");
    hass.refuseSubscribe = false;
    hass.states[ENTITY].state = "unavailable";
    card.hass = { ...hass };
    await wait(5100);
    check(hass.subscriptions.length === 1, "not while unavailable");
    hass.states[ENTITY].state = "2";
    card.hass = { ...hass };
    await wait();
    check(hass.subscriptions.length === 2, "again when it is back");
  },

  async "enter searches once, a tap adds once, and the results close"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    const card = await mount(hass);
    await search(card, "קוטג");
    check(sentOf(hass, "adifli/search").length === 1, "one search");
    check(sentOf(hass, "adifli/search")[0].text === "קוטג", "the words");
    const results = $$(card, ".results button.result");
    check(results.length === 3, "two products and the as-typed row");
    check(results[0].textContent.includes("תנובה · 250 גרם"), "brand and size");
    check(results[1].disabled, "the one on the list takes no tap");
    results[0].click();
    results[0].click();
    await wait();
    const adds = sentOf(hass, "adifli/add");
    check(adds.length === 1 && adds[0].product_id === "p1", "one add");
    check(!$$(card, ".results .result").length, "results closed");
    check($(card, "input").value === "", "the field is empty");
  },

  async "a late answer of an older search is not shown"() {
    const hass = fakeHass();
    let first;
    hass.answers["adifli/search"] = (message) =>
      message.text === "חלב"
        ? new Promise((resolve) => (first = resolve))
        : { products: [copy(PRODUCTS[0])] };
    const card = await mount(hass);
    await search(card, "חלב");
    await search(card, "קוטג");
    first({ products: copy(PRODUCTS) });
    await wait();
    check($$(card, ".results button.result").length === 2, "the newer answer stays");
  },

  async "an add that fails keeps the results and the words"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
    hass.answers["adifli/add"] = () => Promise.reject({ message: "Adifli said no" });
    const card = await mount(hass);
    await search(card, "קוטג");
    $$(card, ".results button.result")[0].click();
    await wait();
    check(hass.toasts[0] === "Adifli said no", "the error's own message");
    check($$(card, ".results button.result").length === 3, "still open");
    check($(card, "input").value === "קוטג", "the words stay");
  },

  async "nothing found still offers the words as typed"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({ products: [] });
    const card = await mount(hass);
    await search(card, "נייר אפייה");
    check($(card, ".results").textContent.includes("Nothing found"), "says so");
    $(card, ".results button.typed").click();
    await wait();
    const call = hass.services[0];
    check(call.service === "add_item" && call.data.item === "נייר אפייה", "add_item");
    check(!$$(card, ".results .result").length, "closed");
  },

  async "a hostile name is shown as text"() {
    const view = copy(VIEW);
    view.items[0].name = '<img src=x onerror="window.pwned=1">';
    view.name = "<b>bold</b>";
    const hass = fakeHass();
    hass.answers["adifli/search"] = () => ({
      products: [{ ...PRODUCTS[0], name: "<script>window.pwned=1<\/script>" }],
    });
    const card = await mount(hass, view);
    await search(card, "<i>x</i>");
    await wait(50);
    check(row(card, "a").querySelector(".name").textContent.startsWith("<img"), "as text");
    check($$(card, "img").every((img) => img.getAttribute("src") === PICTURE), "no new img");
    check(!$(card, "b, i, script") && !window.pwned, "nothing was parsed");
  },

  async "a picture that fails, or is not https, shows the basket"() {
    const view = copy(VIEW);
    view.items[1].image = "javascript:alert(1)";
    const card = await mount(fakeHass(), view);
    check(!$(row(card, "b"), "img"), "no img for a link that is not https");
    $(row(card, "a"), "img").dispatchEvent(new Event("error"));
    check(!$(row(card, "a"), "img"), "the broken img is gone");
    check($(row(card, "a"), '.pic.none ha-icon[icon="mdi:basket-outline"]'), "basket");
  },

  async "Hebrew is right to left with Hebrew texts"() {
    const card = await mount(fakeHass("he"));
    check($(card, "ha-card").dir === "rtl", "rtl");
    check($(card, "input").placeholder === "הוספת מוצר", "placeholder");
    check($(card, ".total").getAttribute("dir") === "ltr", "money stays left to right");
    const german = await mount(fakeHass("de"));
    check($(german, "input").placeholder === "Add a product", "other languages read English");
  },

  async "the direction follows the setting, and on auto the list's name"() {
    const named = (name) => ({ ...copy(VIEW), name });
    // An English Home Assistant with a Hebrew list: right to left.
    check($(await mount(fakeHass("en")), "ha-card").dir === "rtl", "auto, Hebrew name");
    check($(await mount(fakeHass("en"), named("Weekly")), "ha-card").dir === "ltr", "auto, English name");
    check($(await mount(fakeHass("en"), named("2 קניות")), "ha-card").dir === "rtl", "first letter, not first character");
    check($(await mount(fakeHass("he"), named("Weekly")), "ha-card").dir === "rtl", "a Hebrew Home Assistant");
    const card = await mount(fakeHass("en"));
    card.setConfig({ entity: ENTITY, direction: "ltr" });
    check($(card, "ha-card").dir === "ltr", "set to left to right");
    card.setConfig({ entity: ENTITY, direction: "rtl" });
    check($(card, "ha-card").dir === "rtl", "set to right to left");
    check(card.hass.subscriptions.length === 1, "a setting does not subscribe again");
    const form = customElements.get("adifli-list-card").getConfigForm();
    check(form.schema[1].name === "direction", "in the editor");
    check(form.computeLabel(form.schema[1]) === "Text direction", "with a label");
  },

  async "a row says where it is cheaper, or where it is sold at all"() {
    const view = copy(VIEW);
    view.items[0].cheaper = { chain: "רמי לוי", difference: "1.20", price: "11.80" };
    view.items[1].cheaper = { chain: "ויקטורי", difference: null, price: "9.90" };
    const card = await mount(fakeHass("en"), view);
    const first = $(row(card, "a"), ".elsewhere").textContent;
    check(first.includes("₪1.20") && first.includes("less at רמי לוי"), first);
    const second = $(row(card, "b"), ".elsewhere").textContent;
    check(second.includes("₪9.90") && second.includes("at ויקטורי") && !second.includes("less"), second);
    check(!$(row(card, "c"), ".elsewhere"), "none where there is nothing to say");
  },

  async "the chip opens the branches, a new view redraws them in place, Escape closes"() {
    const view = copy(VIEW);
    view.branches = [
      { chain: "אושר עד", branch: "סגולה", total: "24.85", priced: 2, of: 2, mine: true },
      { chain: "רמי לוי", branch: "בני ברק", total: "21.65", priced: 2, of: 2, mine: false },
      { chain: "ויקטורי", branch: "גבעתיים", total: "9.00", priced: 1, of: 2, mine: false },
    ];
    const hass = fakeHass("en");
    const card = await mount(hass, view);
    const dialog = $(card, "dialog");
    check(!dialog.open, "closed at first");
    $(card, ".chips button.chip").click();
    check(dialog.open && dialog.matches(":modal"), "a modal dialog, in the top layer");
    const rows = () => $$(dialog, ".row").map((r) => r.textContent);
    check(rows().length === 3, "three branches");
    check(rows()[0].includes("My branch") && rows()[0].includes("₪24.85"), rows()[0]);
    check(rows()[2].includes("1 of 2 items"), "what a branch lacks");
    check(!rows()[1].includes("of 2 items"), "nothing said of a full basket");
    const next = copy(view);
    next.branches[1].total = "20.00";
    hass.subscriptions[0].callback({ view: next });
    check($(card, "dialog") === dialog && dialog.open, "the same dialog, still open");
    check(rows()[1].includes("₪20.00"), "with the new total");
    dialog.dispatchEvent(new Event("cancel", { cancelable: true }));
    dialog.close(); // what Escape does after `cancel`
    check(!dialog.open, "closed");
    $(card, ".chips button.chip").click();
    document.getElementById("stage").replaceChildren();
    check(!dialog.open, "a card taken off the page closes it");
  },

  async "with one branch the chip is not a button"() {
    const view = copy(VIEW);
    view.branches = [{ chain: "אושר עד", branch: "סגולה", total: "24.85", priced: 2, of: 2, mine: true }];
    const card = await mount(fakeHass("en"), view);
    check(!$(card, ".chips button") && $(card, ".chips .chip.good"), "plain chip");
  },

  async "with My Branch the cheapest a plain chip still opens the branches"() {
    const view = { ...copy(VIEW), cheaper: null };
    view.branches = [
      { chain: "אושר עד", branch: "סגולה", total: "20.80", priced: 2, of: 2, mine: true },
      { chain: "רמי לוי", branch: "בני ברק", total: "21.80", priced: 2, of: 2, mine: false },
    ];
    const card = await mount(fakeHass("en"), view);
    const chip = $(card, '[data-key="branches"]');
    check(chip.textContent === "Branches" && chip.matches("button.chip.plain"), "says Branches");
    check(!$(card, ".chips .chip.good"), "nothing is cheaper");
    chip.click();
    check($(card, "dialog").open && $$($(card, "dialog"), ".row").length === 2, "opens them");
    $(card, "dialog").close();
    const alone = await mount(fakeHass("en"), { ...view, branches: [view.branches[0]] });
    check(!$(alone, '[data-key="branches"]'), "no chip with one branch");
  },

  async "a remembered product is one tap, in the item's place"() {
    const view = copy(VIEW);
    view.items[2].remembered = { id: "p9", name: "נייר אפייה סנו 20 מטר" };
    const hass = fakeHass("en");
    const card = await mount(hass, view);
    const chip = $(row(card, "c"), ".chip.use");
    check(chip.textContent === "נייר אפייה סנו 20 מטר", "names the product");
    chip.click();
    chip.click();
    await wait();
    const adds = sentOf(hass, "adifli/add");
    check(adds.length === 1, "once");
    check(adds[0].product_id === "p9" && adds[0].replaces === "c", "the product, for that item");
    check(!$(row(card, "a"), ".chip.use"), "no chip where nothing is remembered");
    const label = chip.getAttribute("aria-label");
    check(label.includes("נייר אפייה סנו 20 מטר") && label.includes(view.items[2].name), label);
    const pick = $(row(card, "c"), '[data-key="pick:c"]');
    check(!pick || pick.getAttribute("aria-label") !== label, "not the pick button's words");
  },

  async "a remembered product Adifli refuses says so and can be tapped again"() {
    const view = copy(VIEW);
    view.items[2].remembered = { id: "p9", name: "נייר אפייה" };
    const hass = fakeHass("en");
    hass.answers["adifli/add"] = () => {
      throw { code: "home_assistant_error", message: "Adifli said no" };
    };
    const card = await mount(hass, view);
    $(row(card, "c"), ".chip.use").click();
    await wait();
    check(hass.toasts.length === 1, "said once");
    check($(row(card, "c"), ".chip.use").getAttribute("aria-disabled") !== "true", "not busy any more");
    $(row(card, "c"), ".chip.use").click();
    await wait();
    check(sentOf(hass, "adifli/add").length === 2, "a second tap is sent");
  },

  async "a product to buy has a bell only where the server takes alerts"() {
    const without = await mount(fakeHass("en"));
    check(!$(without, ".bell"), "no bell on a view that names no alerts");
    const closed = await mount(fakeHass("en"), { ...copy(VIEW), alerts: false });
    check(!$(closed, ".bell"), "no bell where alerts are closed");
    const card = await mount(fakeHass("en"), { ...copy(VIEW), alerts: true });
    check($$(card, ".bell").length === 2, "a bell on each product to buy");
    const top = $(row(card, "a"), ".side .top");
    check(top && top.firstElementChild.classList.contains("bell"), "by the price, before it");
    check(!$(row(card, "c"), ".top"), "free text has neither bell nor price");
    check(!$(row(closed, "a"), ".top .bell") && $(row(closed, "a"), ".top .price"),
      "the price alone where alerts are closed");
    const unpriced = copy(VIEW);
    unpriced.alerts = true;
    unpriced.items[0].total = null;
    const lone = $(row(await mount(fakeHass("en"), unpriced), "a"), ".side .top");
    check(lone && lone.children.length === 1 && lone.firstElementChild.classList.contains("bell"),
      "the bell alone on a product with no price");
    check(!$(row(card, "c"), ".bell"), "none on free text");
    $(card, ".fold .open").click();
    check(!$(row(card, "d"), ".bell"), "none on a bought row");
    const bell = $(row(card, "a"), ".bell");
    check(bell.getAttribute("aria-pressed") === "false", "not set");
    check(bell.getAttribute("aria-label") === `Price alert for ${VIEW.items[0].name}`, "label");
    check($(bell, "ha-icon").getAttribute("icon") === "mdi:bell-outline", "outline");
    check(!$(bell, ".target"), "no target before one is set");
  },

  async "a tap on the bell sets the alert once, and a tap on a set one removes it"() {
    const hass = fakeHass("en");
    const view = { ...copy(VIEW), alerts: true };
    const card = await mount(hass, view);
    $(row(card, "a"), ".bell").click();
    check($(row(card, "a"), ".bell").classList.contains("busy"), "busy on its way");
    $(row(card, "a"), ".bell").click();
    await wait();
    let sent = sentOf(hass, "adifli/alert");
    check(sent.length === 1, "once");
    check(sent[0].item_id === "a" && sent[0].on === true && sent[0].entity_id === ENTITY, "on");
    check(!$(row(card, "a"), ".bell").classList.contains("busy"), "not busy after");
    view.items[0].alert = { id: "x1", target: "5.40", ours: true };
    hass.subscriptions[0].callback({ view: copy(view) });
    const set = $(row(card, "a"), ".bell");
    check(set.getAttribute("aria-pressed") === "true", "set");
    check($(set, "ha-icon").getAttribute("icon") === "mdi:bell", "filled");
    check($(set, ".target").textContent === "₪5.40", "shows the target");
    check($(set, ".target").getAttribute("dir") === "ltr", "money left to right");
    check(set.getAttribute("aria-label").includes("5.40"), "says the target");
    check(set.getAttribute("aria-disabled") !== "true", "can be tapped");
    set.click();
    await wait();
    sent = sentOf(hass, "adifli/alert");
    check(sent.length === 2 && sent[1].item_id === "a" && sent[1].on === false, "off");
  },

  async "the bell of an alert set on the phone is set and does nothing"() {
    const hass = fakeHass("he");
    const view = { ...copy(VIEW), alerts: true };
    view.items[1].alert = { id: "x2", target: "6.90", ours: false };
    const card = await mount(hass, view);
    const bell = $(row(card, "b"), ".bell");
    check(bell.getAttribute("aria-pressed") === "true", "set");
    check(bell.getAttribute("aria-disabled") === "true", "not to be tapped");
    check($(bell, ".target").textContent === "₪6.90", "its target");
    check(bell.getAttribute("aria-label").startsWith("התראת מחיר"), "in Hebrew");
    bell.click();
    await wait();
    check(!sentOf(hass, "adifli/alert").length, "nothing is sent");
  },

  async "an alert Adifli refuses says why in Home Assistant's words and can be tapped again"() {
    const hass = fakeHass("en");
    hass.localize = (key) =>
      key === "component.adifli.exceptions.alert_limit.message" ? "No room (localized)" : "";
    hass.answers["adifli/alert"] = () => {
      throw { code: "home_assistant_error", message: "raw", translation_key: "alert_limit" };
    };
    const card = await mount(hass, { ...copy(VIEW), alerts: true });
    $(row(card, "a"), ".bell").focus();
    $(row(card, "a"), ".bell").click();
    await wait();
    check(hass.toasts.length === 1 && hass.toasts[0] === "No room (localized)", hass.toasts.join());
    const bell = $(row(card, "a"), ".bell");
    check(bell.getAttribute("aria-pressed") === "false", "still not set");
    check(card.shadowRoot.activeElement === bell, "the focus stays on the bell");
    bell.click();
    await wait();
    check(sentOf(hass, "adifli/alert").length === 2, "a second tap is sent");
  },

  async "the direction is the title's, before the first view and with the list gone"() {
    const hebrew = fakeHass("en");
    hebrew.states[ENTITY].attributes.friendly_name = "קניות";
    const before = await mount(hebrew, NO_VIEW);
    check($(before, "ha-card").dir === "rtl", "by the entity's name, before a view");
    hebrew.subscriptions[0].callback({ view: copy(VIEW) });
    check($(before, "ha-card").dir === "rtl", "and it does not flip when the view comes");
    check($(await mount(hebrew, null), "ha-card").dir === "rtl", "a list that is gone");
    check($(await mount(fakeHass("en"), NO_VIEW), "ha-card").dir === "ltr", "an English name");
    const arabic = fakeHass("en");
    arabic.states[ENTITY].attributes.friendly_name = "ﻗﺎﺋﻤﺔ";
    check($(await mount(arabic, NO_VIEW), "ha-card").dir === "rtl", "Arabic presentation forms");
  },

  async "the card's own words read in the language's direction"() {
    const english = await mount(fakeHass("en"));
    check($(english, "ha-card").dir === "rtl", "a Hebrew list");
    check($(english, "ha-card").style.getPropertyValue("--said") === "ltr", "English words");
    check(getComputedStyle($(english, ".note")).direction === "ltr", "the rule uses it");
    const hebrew = await mount(fakeHass("he"));
    check($(hebrew, "ha-card").style.getPropertyValue("--said") === "rtl", "Hebrew words");
  },

  async "the branches close by their button, a tap around them, another list and a list gone"() {
    const view = copy(VIEW);
    view.branches = [
      { chain: "אושר עד", branch: "סגולה", total: "24.85", priced: 2, of: 2, mine: true },
      { chain: "רמי לוי", branch: "בני ברק", total: "21.65", priced: 2, of: 2, mine: false },
    ];
    const hass = fakeHass("en");
    const card = await mount(hass, view);
    const dialog = $(card, "dialog");
    const open = () => $(card, '[data-key="branches"]').click();
    open();
    $(dialog, ".bar button").click();
    check(!dialog.open, "the close button");
    open();
    $(dialog, ".row").click();
    check(dialog.open, "a tap inside leaves it open");
    dialog.click();
    check(!dialog.open, "a tap around it");
    open();
    hass.subscriptions[0].callback({ view: { ...copy(view), branches: [view.branches[0]] } });
    check(!dialog.open, "one branch left");
    hass.subscriptions[0].callback({ view: copy(view) });
    open();
    hass.subscriptions[0].callback({ view: null });
    check(!dialog.open && !$$(dialog, ".row").length, "the list is gone: closed, no old rows");
    hass.subscriptions[0].callback({ view: copy(view) });
    open();
    card.setConfig({ entity: OTHER });
    check(!dialog.open && !$$(dialog, ".row").length, "another list");
  },

  async "the keyboard stays on the chip through a new view and returns to it on close"() {
    const view = copy(VIEW);
    view.branches = Array.from({ length: 8 }, (_, n) => ({
      chain: `רשת ${n}`, branch: `סניף ${n}`, total: `${20 + n}.00`, priced: 2, of: 2, mine: n === 0,
    }));
    const hass = fakeHass("en");
    const card = await mount(hass, view);
    const chip = () => $(card, '[data-key="branches"]');
    const first = chip();
    first.focus();
    hass.subscriptions[0].callback({ view: copy(view) });
    check(chip() !== first, "the chip was built again");
    check(card.shadowRoot.activeElement === chip(), "and has the keyboard");
    chip().click();
    const dialog = $(card, "dialog");
    dialog.style.maxHeight = "120px";
    dialog.scrollTop = 60;
    check(dialog.scrollTop === 60, "scrolled");
    hass.subscriptions[0].callback({ view: copy(view) });
    check(dialog.scrollTop === 60, "a new view keeps the place");
    dialog.close();
    // The browser fires `close` in a task of its own, not reliably under
    // the runner's virtual time.
    dialog.dispatchEvent(new Event("close"));
    check(card.shadowRoot.activeElement === chip(), "back on the chip");
  },

  async "shopping mode fills the screen with what is left to buy, by aisle"() {
    const hass = fakeHass("en");
    const card = await mount(hass, SHOP_VIEW);
    const dialog = $(card, "dialog.shop");
    const cart = $(card, '[data-key="shop"]');
    check(cart.getAttribute("aria-label") === "Shopping mode" && !cart.hidden, "the cart");
    cart.focus();
    cart.click();
    check(dialog.open && dialog.matches(":modal"), "a modal dialog");
    const box = dialog.getBoundingClientRect();
    check(box.width === innerWidth && box.height === innerHeight, "the whole screen");
    check($(dialog, ".count").textContent === "1 of 4", "bought of all");
    check($(dialog, ".total").textContent === "₪124.50", "the total");
    const lines = $$(dialog, ".shoprows > *").map((node) =>
      node.matches(".aisle") ? `# ${node.textContent}` : node.dataset.shop,
    );
    // Walking order, not the list's: produce, then dairy, then the paper.
    check(
      lines.join() === "# Fruit and vegetables,b,# Dairy and eggs,a,# Cleaning and paper,c",
      lines.join(),
    );
    check(!$(dialog, '[data-shop="d"]'), "the bought one is not there");
    const milk = $(dialog, '[data-shop="a"]');
    check(milk.textContent.includes("× 2") && milk.textContent.includes("₪13.00"), milk.textContent);
    check($(dialog, '[data-shop="b"]').textContent.includes("1.5 kg"), "a weight");
    check(!$(dialog, '[data-shop="c"]').textContent.includes("×"), "one is not counted");
    check($(milk, "img"), "with its picture");
    $(dialog, ".bar button").click();
    check(!dialog.open, "the close button");
    dialog.dispatchEvent(new Event("close"));
    check(card.shadowRoot.activeElement === cart, "the keyboard is back on the cart");
  },

  async "a tap in shopping mode ticks once, and the row leaves when Adifli has it"() {
    const hass = fakeHass("en");
    const card = await mount(hass, SHOP_VIEW);
    $(card, '[data-key="shop"]').click();
    const dialog = $(card, "dialog.shop");
    const first = $(dialog, '[data-shop="b"]');
    first.focus();
    first.click();
    $(dialog, '[data-shop="b"]').click();
    await wait();
    check(hass.services.length === 1, "one call");
    const call = hass.services[0];
    check(call.service === "update_item" && call.data.item === "b", "that item");
    check(call.data.status === "completed" && call.target.entity_id === ENTITY, "ticked on this list");
    const next = copy(SHOP_VIEW);
    next.items[1].done = true;
    hass.subscriptions[0].callback({ view: next });
    check(!$(dialog, '[data-shop="b"]') && dialog.open, "gone, still open");
    check($(dialog, ".count").textContent === "2 of 4", "counted");
    check(!$$(dialog, ".aisle").some((a) => a.textContent === "Fruit and vegetables"), "no empty aisle");
    check(card.shadowRoot.activeElement === $(dialog, '[data-shop="a"]'), "the keyboard is on the next row");
    next.items.forEach((item) => { item.done = true; });
    hass.subscriptions[0].callback({ view: copy(next) });
    check($(dialog, ".note").textContent === "Everything is bought", "all bought");
    check(card.shadowRoot.activeElement === $(dialog, ".bar button"), "the keyboard is on Close");
    check($(card, '[data-key="shop"]').hidden, "no cart with nothing to buy");
  },

  async "a tick that fails says so inside shopping mode, until the next tap"() {
    const hass = fakeHass("he");
    const card = await mount(hass, SHOP_VIEW);
    $(card, '[data-key="shop"]').click();
    const dialog = $(card, "dialog.shop");
    hass.failService = true;
    $(dialog, '[data-shop="a"]').click();
    await wait();
    const failed = $(dialog, ".failed");
    check(failed.textContent === "זה לא הצליח. נסו שוב" && failed.getAttribute("role") === "alert", "said");
    check(!$(dialog, '[data-shop="a"]').matches(".busy"), "the row can be tapped again");
    hass.failService = false;
    $(dialog, '[data-shop="a"]').click();
    check(failed.textContent === "", "cleared by the next tap");
    await wait();
    check(failed.textContent === "" && hass.services.length === 2, "and it went through");
    check($(dialog, ".aisle").textContent === "ירקות ופירות", "Hebrew aisles");
  },

  async "shopping mode closes with the list, another list and the card"() {
    const hass = fakeHass("en");
    const card = await mount(hass, SHOP_VIEW);
    const dialog = $(card, "dialog.shop");
    const open = () => $(card, '[data-key="shop"]').click();
    open();
    hass.subscriptions[0].callback({ view: null });
    check(!dialog.open && $(card, '[data-key="shop"]').hidden, "the list is gone");
    hass.subscriptions[0].callback({ view: copy(SHOP_VIEW) });
    open();
    card.setConfig({ entity: OTHER });
    check(!dialog.open, "another list");
    const again = await mount(fakeHass("en"), SHOP_VIEW);
    $(again, '[data-key="shop"]').click();
    const shop = $(again, "dialog.shop");
    document.getElementById("stage").replaceChildren();
    check(!shop.open, "a card taken off the page");
    // A view without aisles (an older server side) still lists the items.
    const plain = await mount(fakeHass("en"));
    $(plain, '[data-key="shop"]').click();
    check($$($(plain, "dialog.shop"), ".shoprow").length === 3, "rows");
    check(!$($(plain, "dialog.shop"), ".aisle"), "no headings");
  },

  async "the regulars are chips under an empty search field, one tap each"() {
    const view = copy(VIEW);
    view.regulars = [
      { id: "p7", name: "קוטג' 5% תנובה" },
      { id: null, name: "נרות שבת" },
    ];
    const hass = fakeHass("en");
    const card = await mount(hass, view);
    const chips = () => $$(card, ".regulars .chip");
    check($(card, ".regulars").getAttribute("aria-label") === "Bought often", "the group's name");
    check(chips().map((chip) => chip.textContent).join("|") === "קוטג' 5% תנובה|נרות שבת", "two chips");
    // A product goes in by its id, with no search.
    chips()[0].focus();
    chips()[0].click();
    check(chips()[0].matches(".busy") && chips()[1].getAttribute("aria-disabled") === "true", "busy");
    chips()[1].click();
    check(card.shadowRoot.activeElement === chips()[0], "the keyboard stays on the chip");
    await wait();
    const adds = sentOf(hass, "adifli/add");
    check(adds.length === 1 && adds[0].product_id === "p7" && !("replaces" in adds[0]), "the product, once");
    check(hass.services.length === 0 && !sentOf(hass, "adifli/search").length, "nothing else");
    // Words go in as they were written.
    chips()[1].click();
    await wait();
    const call = hass.services[0];
    check(call.service === "add_item" && call.data.item === "נרות שבת", "the words");
    check(call.target.entity_id === ENTITY, "to this list");
    // Typing, and an open search, hide them; an emptied field brings them back.
    $(card, "input").value = "ח";
    $(card, "input").dispatchEvent(new Event("input"));
    check(chips().length === 0, "hidden while typing");
    $(card, "input").value = "";
    $(card, "input").dispatchEvent(new Event("input"));
    check(chips().length === 2, "back with an empty field");
    await search(card, "חלב");
    check(chips().length === 0, "hidden with results open");
    // On the list now: Adifli leaves it out of the next view.
    const next = copy(view);
    next.regulars = [view.regulars[1]];
    hass.subscriptions[0].callback({ view: next });
    $(card, ".round[aria-label='Close']").click();
    check(chips().length === 1 && chips()[0].textContent === "נרות שבת", "the view decides");
  },

  async "products that read the same are told apart by their barcode"() {
    const hass = fakeHass("en");
    const same = (id, size = null) => ({
      id, name: "נוזל ומרכך כביסה כבי", brand: null, size, image: null, by_weight: false, on_list: false,
    });
    hass.answers["adifli/search"] = () => ({
      products: [
        same("gtin:7290020228055:each"),
        same("gtin:7290020228062:each"),
        same("gtin:7290020228086:each", "3 ליטר"),
        same("source:x:y:z:each"),
        { ...same("gtin:7290000000008:each"), name: "חלב" },
      ],
    });
    const card = await mount(hass);
    await search(card, "נוזל כביסה");
    const subs = $$(card, ".results .result .sub").map((sub) => sub.textContent);
    check(subs[0] === "7290020228055" && subs[1] === "7290020228062", subs.join("|"));
    check(subs[2] === "3 ליטר", "a size already tells it apart");
    check(subs[3] === "", "no barcode to show");
    check(subs[4] === "", "a name of its own needs none");
  },

  async "a second after the products arrive their prices are asked for once, and shown"() {
    const hass = fakeHass("en");
    const product = (id, by_weight = false) => ({
      id, name: "נוזל ומרכך כביסה כבי", brand: null, size: null, image: null, by_weight, on_list: false,
    });
    hass.answers["adifli/search"] = () => ({
      products: [product("gtin:1:each"), product("gtin:2:each"), product("gtin:3:kg", true), product("gtin:4:each")],
    });
    hass.answers["adifli/priced"] = () => ({
      "gtin:1:each": { price: "24.90", promotion: "2 ב-40 ₪", sold: true },
      "gtin:2:each": { price: null, promotion: null, sold: false },
      "gtin:3:kg": { price: "7.90", promotion: null, sold: true },
    });
    const card = await mount(hass);
    await search(card, "נוזל כביסה");
    await wait(900);
    check(!sentOf(hass, "adifli/priced").length, "not before a second");
    check(!$(card, ".results .price"), "no prices yet");
    $$(card, ".results button.result")[2].focus();
    await wait(200);
    const asked = sentOf(hass, "adifli/priced");
    check(asked.length === 1 && asked[0].entity_id === ENTITY, "asked once");
    check(asked[0].product_ids.join() === "gtin:1:each,gtin:2:each,gtin:3:kg,gtin:4:each", "for what is shown");
    const rows = $$(card, ".results button.result");
    check($(rows[0], ".price").textContent === "₪24.90", "the price at my branch");
    check($(rows[0], ".chip").textContent === "2 ב-40 ₪", "its promotion");
    check(!$(rows[1], ".price") && $(rows[1], ".nothere").textContent === "Not at אושר עד", "not sold there");
    check($(rows[2], ".cost").textContent === "₪7.90 / kg", "a weight is priced by the kilo");
    check(!$(rows[3], ".price") && !$(rows[3], ".nothere") && !$(rows[3], ".chip"), "nothing known, nothing said");
    // v0.6.3's barcode still tells apart what reads the same.
    check($(rows[0], ".sub").textContent === "1", "the barcode stays");
    check(card.shadowRoot.activeElement === rows[2], "the keyboard stays on its product");
    // The same words again: what is priced is not asked about twice.
    $(card, "input").value = "נוזל כביסה כבי";
    $(card, "input").dispatchEvent(new Event("input"));
    await wait(1700);
    check(sentOf(hass, "adifli/priced").length === 2, "only the product not priced yet");
    check(sentOf(hass, "adifli/priced")[1].product_ids.join() === "gtin:4:each", "by its id");
    // A closed search forgets them: the next one asks afresh.
    $(card, "form .round").click();
    await search(card, "נוזל כביסה");
    check(!$(card, ".results .price"), "closed: the prices are gone");
    await wait(1100);
    check(sentOf(hass, "adifli/priced")[2].product_ids.length === 4, "and asked again");
  },

  async "words still being typed are not priced, and neither is a closed search"() {
    const hass = fakeHass();
    hass.answers["adifli/search"] = (message) => ({
      products: [{ ...copy(PRODUCTS[0]), id: `gtin:${message.text.length}:each` }],
    });
    hass.answers["adifli/priced"] = () => ({});
    const card = await mount(hass);
    await search(card, "קוטג");
    await wait(600);
    await search(card, "קוטג' תנובה");
    await wait(1100);
    const asked = sentOf(hass, "adifli/priced");
    check(asked.length === 1 && asked[0].product_ids.join() === "gtin:11:each", "only the last words");
    await search(card, "קוטג' 5%");
    $(card, "form .round").click();
    await wait(1100);
    check(sentOf(hass, "adifli/priced").length === 1, "closed before the second: not asked");
    await search(card, "קוטג' 9%");
    document.getElementById("stage").replaceChildren();
    await wait(1100);
    check(sentOf(hass, "adifli/priced").length === 1, "off the page: not asked");
  },

  async "a server with no prices leaves the products as they were, and says nothing"() {
    for (const answer of [() => ({}), () => Promise.reject({ message: "no answer" })]) {
      const hass = fakeHass();
      hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
      hass.answers["adifli/priced"] = answer;
      const card = await mount(hass);
      await search(card, "קוטג");
      const before = $(card, ".results").textContent;
      await wait(1100);
      check(sentOf(hass, "adifli/priced").length === 1, "asked");
      check($(card, ".results").textContent === before, "the same products, the same words");
      check(!$(card, ".results .price") && !$(card, ".results .nothere"), "no prices");
      check(!hass.toasts.length, "nothing is said");
    }
  },

  async "a tapped regular that left gives the keyboard to the search field"() {
    const view = copy(VIEW);
    view.regulars = [{ id: "p7", name: "קוטג'" }, { id: null, name: "נרות" }];
    const hass = fakeHass("en");
    const card = await mount(hass, view);
    const chip = $(card, ".regulars .chip");
    chip.focus();
    chip.click();
    await wait();
    // Adifli has it: the next view offers only the other one.
    hass.subscriptions[0].callback({ view: { ...copy(view), regulars: [view.regulars[1]] } });
    check(card.shadowRoot.activeElement === $(card, "input"), "on the search field");
    check($$(card, ".regulars .chip").length === 1, "one chip left");
    // After a tap the field is left alone: focusing it opens the phone's keyboard.
    const tapped = await mount(fakeHass("en"), view);
    tapped._byKeys = () => false;
    $(tapped, ".regulars .chip").focus();
    $(tapped, ".regulars .chip").click();
    await wait();
    tapped.hass.subscriptions[0].callback({ view: { ...copy(view), regulars: [view.regulars[1]] } });
    check(tapped.shadowRoot.activeElement !== $(tapped, "input"), "not on the field after a tap");
    const asked = [];
    const byKeys = customElements.get("adifli-list-card").prototype._byKeys;
    check(byKeys({ matches: (rule) => asked.push(rule) > 0 }) && asked[0] === ":focus-visible", "by :focus-visible");
  },

  async "a regular answered after another list was set leaves that list's add alone"() {
    const view = copy(VIEW);
    view.regulars = [{ id: "p7", name: "קוטג'" }];
    const hass = fakeHass("en");
    const answers = [];
    hass.answers["adifli/add"] = () => new Promise((resolve) => { answers.push(resolve); });
    const card = await mount(hass, view);
    $(card, ".regulars .chip").click();
    await wait();
    card.setConfig({ entity: OTHER });
    await wait();
    hass.subscriptions.at(-1).callback({ view: copy(view) });
    $(card, ".regulars .chip").click();
    await wait();
    check($(card, ".regulars .chip").matches(".busy"), "the new list's add is on its way");
    answers[0](null);
    await wait();
    check($(card, ".regulars .chip").matches(".busy"), "the old answer did not end it");
    answers[1](null);
    await wait();
    check(!$(card, ".regulars .chip").matches(".busy"), "its own answer does");
  },

  async "a regular Adifli refuses says so, and a view without regulars shows none"() {
    const view = copy(VIEW);
    view.regulars = [{ id: "p7", name: "קוטג'" }];
    const hass = fakeHass("en");
    hass.answers["adifli/add"] = () => {
      throw { code: "home_assistant_error", message: "Adifli said no" };
    };
    const card = await mount(hass, view);
    $(card, ".regulars .chip").click();
    await wait();
    check(hass.toasts.length === 1 && hass.toasts[0] === "Adifli said no", "said");
    check(!$(card, ".regulars .chip").matches(".busy"), "can be tapped again");
    const old = await mount(fakeHass("en"));
    check(!$(old, ".regulars .chip"), "none");
    check(getComputedStyle($(old, ".regulars")).display === "none", "and no gap");
  },

  async "the keyboard in shopping mode stays on its item, whatever arrives"() {
    const hass = fakeHass("en");
    const card = await mount(hass, SHOP_VIEW);
    $(card, '[data-key="shop"]').click();
    const dialog = $(card, "dialog.shop");
    const focused = () => card.shadowRoot.activeElement.dataset.shop;
    $(dialog, '[data-shop="a"]').focus();
    // Someone adds bread at home: it comes in above the milk.
    const more = copy(SHOP_VIEW);
    more.items.push({ ...copy(SHOP_VIEW.items[0]), id: "e", name: "לחם", aisle: "bakery" });
    hass.subscriptions[0].callback({ view: more });
    check($$(dialog, ".shoprow").map((r) => r.dataset.shop).join() === "b,e,a,c", "bread before milk");
    check(focused() === "a", "still on the milk, not on what took its place");
    // The last row is bought while others remain: the new last row has it.
    $(dialog, '[data-shop="c"]').focus();
    const less = copy(more);
    less.items[2].done = true;
    hass.subscriptions[0].callback({ view: less });
    check(focused() === "a", "on the row now last");
  },

  async "an aisle the card has no words for is Other, and Other is last"() {
    const view = copy(SHOP_VIEW);
    view.aisles = [...view.aisles, "garden"];
    view.items[1].aisle = "garden";
    view.items[0].aisle = "other";
    const card = await mount(fakeHass("en"), view);
    check($$(card, ".rows .row").length === 3, "the card still draws its rows");
    $(card, '[data-key="shop"]').click();
    const lines = $$($(card, "dialog.shop"), ".shoprows > *").map((node) =>
      node.matches(".aisle") ? `# ${node.textContent}` : node.dataset.shop,
    );
    check(lines.join() === "# Cleaning and paper,c,# Other,a,b", lines.join());
  },

  async "shopping mode is named, its rows are checkboxes and its words read their way"() {
    const hass = fakeHass("en");
    const card = await mount(hass, SHOP_VIEW);
    $(card, '[data-key="shop"]').click();
    const dialog = $(card, "dialog.shop");
    check(dialog.getAttribute("aria-label") === "Shopping mode", "the dialog's name");
    check($(dialog, ".count").getAttribute("aria-live") === "polite", "the count is said");
    check($(dialog, ".bar button").getAttribute("aria-label") === "Close", "the close button");
    const milk = () => $(dialog, '[data-shop="a"]');
    check(milk().getAttribute("role") === "checkbox" && milk().getAttribute("aria-checked") === "false", "a checkbox");
    check(!milk().hasAttribute("aria-disabled"), "not busy");
    hass.callService = () => new Promise(() => {});
    milk().click();
    check(milk().getAttribute("aria-disabled") === "true" && milk().matches(".busy"), "busy while it is sent");
    // An English card on a Hebrew list: its own words read left to right.
    check($(card, "ha-card").dir === "rtl", "a Hebrew list");
    for (const part of [".aisle", ".count", ".failed"]) {
      check(getComputedStyle($(dialog, part)).direction === "ltr", part);
    }
  },

  async "a failure said in shopping mode is gone when it opens again"() {
    const hass = fakeHass("en");
    const card = await mount(hass, SHOP_VIEW);
    $(card, '[data-key="shop"]').click();
    const dialog = $(card, "dialog.shop");
    hass.failService = true;
    $(dialog, '[data-shop="a"]').click();
    await wait();
    check($(dialog, ".failed").textContent !== "", "said");
    dialog.close();
    $(card, '[data-key="shop"]').click();
    check($(dialog, ".failed").textContent === "", "not said again");
  },

  async "without a wake lock shopping mode opens all the same, and a late lock is let go"() {
    const real = Object.getOwnPropertyDescriptor(Navigator.prototype, "wakeLock");
    try {
      // A plain http Home Assistant: the browser has no wake lock.
      Object.defineProperty(navigator, "wakeLock", { configurable: true, value: undefined });
      const plain = await mount(fakeHass("en"), SHOP_VIEW);
      $(plain, '[data-key="shop"]').click();
      await wait();
      check($(plain, "dialog.shop").open && $$($(plain, "dialog.shop"), ".shoprow").length === 3, "open, with its rows");
      // The lock is given only after the dialog closed.
      let give;
      const late = { released: false, addEventListener() {}, release() { late.released = true; return Promise.resolve(); } };
      let asked = 0;
      Object.defineProperty(navigator, "wakeLock", {
        configurable: true,
        value: { request: () => { asked += 1; return new Promise((resolve) => { give = resolve; }); } },
      });
      const card = await mount(fakeHass("en"), SHOP_VIEW);
      $(card, '[data-key="shop"]').click();
      $(card, "dialog.shop").close();
      $(card, "dialog.shop").dispatchEvent(new Event("close"));
      give(late);
      await wait();
      check(late.released, "let go at once");
      // Visible again while the lock is held: not asked a second time.
      const held = { addEventListener() {}, release: () => Promise.resolve() };
      asked = 0;
      navigator.wakeLock.request = () => { asked += 1; return Promise.resolve(held); };
      $(card, '[data-key="shop"]').click();
      await wait();
      document.dispatchEvent(new Event("visibilitychange"));
      await wait();
      check(asked === 1, `asked ${asked} times`);
      $(card, "dialog.shop").close();
      $(card, "dialog.shop").dispatchEvent(new Event("close"));
    } finally {
      delete navigator.wakeLock;
      if (real) Object.defineProperty(Navigator.prototype, "wakeLock", real);
    }
  },

  async "the screen is kept awake only while shopping mode is open"() {
    const asked = [];
    const real = Object.getOwnPropertyDescriptor(Navigator.prototype, "wakeLock");
    const lock = () => {
      const made = new EventTarget();
      made.released = false;
      made.release = () => { made.released = true; return Promise.resolve(); };
      asked.push(made);
      return made;
    };
    Object.defineProperty(navigator, "wakeLock", {
      configurable: true,
      value: { request: (kind) => (kind === "screen" ? Promise.resolve(lock()) : Promise.reject()) },
    });
    try {
      const card = await mount(fakeHass("en"), SHOP_VIEW);
      check(asked.length === 0, "not before it opens");
      $(card, '[data-key="shop"]').click();
      await wait();
      check(asked.length === 1 && !asked[0].released, "asked on open");
      // The browser took it back while the tab was hidden.
      asked[0].dispatchEvent(new Event("release"));
      document.dispatchEvent(new Event("visibilitychange"));
      await wait();
      check(asked.length === 2, "asked again when the tab is back");
      $(card, "dialog.shop").close();
      $(card, "dialog.shop").dispatchEvent(new Event("close"));
      check(asked[1].released, "released on close");
      document.dispatchEvent(new Event("visibilitychange"));
      await wait();
      check(asked.length === 2, "and not asked again");
      navigator.wakeLock.request = () => Promise.reject(new Error("NotAllowedError"));
      $(card, '[data-key="shop"]').click();
      await wait();
      check($(card, "dialog.shop").open, "a refusal is silent");
    } finally {
      delete navigator.wakeLock;
      if (real) Object.defineProperty(Navigator.prototype, "wakeLock", real);
    }
  },

  async "a list gone from Adifli, and an empty one, say so without a search field"() {
    const card = await mount(fakeHass(), null);
    check($(card, ".note").textContent === "The list is not available", "gone");
    check($(card, "form").hidden, "no search");
    const empty = await mount(fakeHass(), { ...copy(VIEW), items: [] });
    check($(empty, ".note").textContent === "The list is empty", "empty");
  },

  async "both text tables have the same keys, and the picker finds the card"() {
    const Card = customElements.get("adifli-list-card");
    const keys = (table) => Object.keys(table).sort().join();
    check(keys(Card.texts.en) === keys(Card.texts.he), "same keys");
    check(Card.getStubConfig(fakeHass()).entity === ENTITY, "stub config");
    const selector = Card.getConfigForm().schema[0].selector.entity.filter;
    check(selector.integration === "adifli" && selector.domain === "todo", "form");
    check(window.customCards.some((card) => card.type === "adifli-list-card"), "listed");
    check(Card.nextAmount(1, false, -1) === null, "one less than 1 removes");
    check(Card.nextAmount(99, false, 1) === 99 && Card.nextAmount(0.5, true, -1) === null, "limits");
  },
};

async function shot(spec) {
  const [language, theme, results, width] = spec.split("-");
  document.body.className = theme;
  document.getElementById("stage").style.width = `${width || 360}px`;
  document.getElementById("result").remove();
  const hass = fakeHass(language);
  hass.answers["adifli/search"] = () => ({ products: copy(PRODUCTS) });
  const view = copy(VIEW);
  view.items[0].cheaper = { chain: "רמי לוי", difference: "1.20", price: "11.80" };
  view.items[1].cheaper = { chain: "ויקטורי", difference: null, price: "9.90" };
  view.items[2].remembered = { id: "p9", name: "נייר אפייה סנו 20 מטר" };
  view.alerts = true;
  view.items[0].alert = { id: "x1", target: "5.40", ours: true };
  view.branches = [
    { chain: "אושר עד", branch: "פתח תקווה — סגולה", total: "124.50", priced: 3, of: 3, mine: true },
    { chain: "רמי לוי", branch: "בני ברק", total: "121.30", priced: 3, of: 3, mine: false },
    { chain: "שופרסל", branch: "דיל גבעתיים", total: "131.10", priced: 3, of: 3, mine: false },
    { chain: "ויקטורי", branch: "גבעתיים", total: "89.00", priced: 2, of: 3, mine: false },
  ];
  const card = await mount(hass, view);
  $(card, ".fold .open").click();
  if (results === "1") await search(card, "קוטג");
  if (results === "2") $(card, ".chips button.chip").click();
}

async function run() {
  const failed = [];
  for (const [name, test] of Object.entries(TESTS)) {
    try {
      await test();
    } catch (error) {
      failed.push(`${name}: ${error.message}`);
    }
  }
  document.getElementById("stage").replaceChildren();
  const total = Object.keys(TESTS).length;
  document.getElementById("result").textContent = failed.length
    ? `FAIL ${failed.length}/${total}\n${failed.join("\n")}`
    : `PASS ${total}/${total}`;
}

const wanted = new URLSearchParams(location.search).get("shot");
if (wanted) shot(wanted);
else run();
