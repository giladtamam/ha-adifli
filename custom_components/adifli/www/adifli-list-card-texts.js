// adifli-list-card 0.7.1: its words and its look.
// Loaded by adifli-list-card.js, with the same version in the link.
export const TEXTS = {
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
    not_at: "Not at {branch}",
    bell: "Price alert for {name}",
    bell_on: "Price alert at {target} for {name}",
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
    not_at: "לא ב{branch}",
    bell: "התראת מחיר עבור {name}",
    bell_on: "התראת מחיר ב-{target} עבור {name}",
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

export const STYLE = `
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
  .cost { flex: none; white-space: nowrap; }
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
  .side .top { display: flex; align-items: center; gap: 6px;
    align-self: stretch; justify-content: flex-end; }
  .side .top .bell { margin-inline-end: auto; margin-block-end: 4px; }
  .bell { flex-direction: column; width: auto; min-width: 32px; height: auto;
    min-height: 32px; border-radius: 16px; }
  .bell ha-icon { --mdc-icon-size: 18px; }
  .bell.on { color: var(--primary-color); }
  .bell.busy { opacity: 0.5; }
  .bell[aria-disabled="true"] { cursor: default; }
  .bell .target { font-size: 0.7rem; line-height: 1; }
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
  .result.muted, .typed .what, .nothere, .per, .sheet .title, .note, .n, .aisle,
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
