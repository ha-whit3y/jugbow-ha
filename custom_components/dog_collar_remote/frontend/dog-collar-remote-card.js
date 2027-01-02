/*
 * dog-collar-remote-card.js — the "Trainer remote" dashboard card for Dog Collar Remote
 * ------------------------------------------------------------------------------
 * Served by the Dog Collar Remote integration itself (see __init__.py), so after
 * installing the integration you only add this to a dashboard:
 *
 *     type: custom:dog-collar-remote-card
 *     # optional:
 *     title: Trainer remote      # header text
 *     collar: Rex                # collar selected when the card first loads
 *     transmitter: Kitchen       # transmitter selected when the card first loads
 *     show_transmitter: false    # hide the "Send through" menu (shown by default)
 *     show_settings: false       # hide the gear (only admins see it anyway)
 *
 * What it shows (layout "E" from the design canvas):
 *   - a menu of every collar: its NAME, with its virtual transmitter
 *     (e.g. "DT-61(2/3)") and channel under it
 *   - a "Send through" menu of every PHYSICAL transmitter: any of them can send to
 *     any collar, so pick the one nearest the dog. Each shows its radio chip
 *     and whether it's online.
 *     Both menus are the card's own (see _picker), not the browser's <select>.
 *   - one column per command THIS COLLAR HAS (from its model), each with its
 *     OWN dial (shock goes up to that collar's Max shock level). Set it by
 *     dragging the ring, with − / +, or by tapping the number and typing one
 *   - a gear that opens the settings of the collar, its virtual transmitter and
 *     the physical transmitter, with a link to each one's own page
 *   - a big round button per command that works like the real remote:
 *       press  = sent once
 *       hold   = keeps repeating until you let go (up to the collar's
 *                "Longest hold" limit, enforced by the integration/firmware)
 *   - a STOP button, and the last command sent
 *
 * Where the data comes from: every collar has a "Last command" sensor whose
 * attributes carry everything needed (dog_collar: true, name, remote ID,
 * channel, limits, levels, the level dials' entity IDs and the device ID).
 * The card finds collars by that marker, so it needs no configuration.
 * Transmitters are found the same way: each has a "Status" sensor with
 * collar_transmitter: true, its name, radio chip and device ID.
 *
 * Talking back: dials -> number.set_value on the collar's level entity;
 * buttons -> dog_collar_remote.press (hold: true) on pointer DOWN and dog_collar_remote.release on
 * pointer UP; STOP -> dog_collar_remote.stop. Each call carries the chosen transmitter's
 * device ID as `transmitter`. All safety limits are checked server-side.
 *
 * No build step and no external libraries: plain Web Components.
 */

const CARD_VERSION = "3.3.0";

// Every command, in display order, with its look. A collar shows only the ones
// its model has (the "modes" attribute).
const MODES = [
  { key: "beep",    label: "Beep",    color: "#14B8A6", ink: "#5EEAD4", btnInk: "#04201D" },
  { key: "vibrate", label: "Vibrate", color: "#A78BFA", ink: "#C4B5FD", btnInk: "#1E1040" },
  { key: "light",   label: "Light",   color: "#FDE68A", ink: "#FEF3C7", btnInk: "#3F2A04" },
  { key: "shock",   label: "Shock",   color: "#F59E0B", ink: "#FCD34D", btnInk: "#FCD34D" },
];

// Inline stroke icons (24x24) for the big buttons.
const ICONS = {
  beep:
    '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a10 10 0 0 1 0 14"/>',
  vibrate:
    '<rect x="8" y="4" width="8" height="16" rx="2"/><path d="M4 8v8M20 8v8"/>',
  light:
    '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z"/>',
  shock: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  lock:
    '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  gear:
    '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1"/><circle cx="12" cy="12" r="7"/>',
  back: '<path d="m15 6-6 6 6 6"/>',
  open: '<path d="M14 4h6v6"/><path d="M20 4 11 13"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  tower:
    '<path d="M12 12v10"/><path d="M8.5 8.5a5 5 0 0 1 7 0"/><path d="M5.5 5.5a9 9 0 0 1 13 0"/><circle cx="12" cy="12" r="1.5"/>',
};

// localStorage key for "which collar was selected last" (per browser).
const LS_KEY = "dog-collar-remote-card:selected";
// ...and "which transmitter was selected last".
const LS_TX_KEY = "dog-collar-remote-card:transmitter";

/** The commands this collar has. */
function modesOf(collar) {
  const has = collar.modes || ["beep", "vibrate", "shock"];
  return MODES.filter((m) => has.includes(m.key));
}

function lsGet(key) {
  try {
    return window.localStorage.getItem(key);
  } catch (e) {
    return null;                 // storage blocked: fine, just don't remember
  }
}
function lsSet(key, value) {
  try {
    window.localStorage.setItem(key, value);
  } catch (e) {
    /* ignore */
  }
}

class DogCollarRemoteCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._selected = null;      // device_id of the selected collar
    this._selectedTx = null;    // device_id of the selected transmitter
    this._signature = "";       // collar list fingerprint: rebuild DOM when it changes
    this._held = null;          // {deviceId, txId, mode} while a big button is held down
    this._pending = {};         // "collar|mode" -> {level, max} we just set, until HA confirms it
    this._errText = "";
    this._deafUntil = 0;        // no commands before this time (see _build)
    this._errorTimer = null;
    this._menu = null;          // the open menu: {close(), refresh()}, or null
    this._drag = null;          // {mode, level} while a dial's ring is dragged
    this._editing = null;       // {mode, commit()} while a dial's number is typed
    this._settings = false;     // showing the settings instead of the remote
    this._pairing = false;      // ...and of those, the "Pair" screen
  }

  connectedCallback() {
    // Another app, tab or window in front: let go, as if the finger was lifted.
    this._letGo = () => this._releaseHeld();
    this._hidden = () => document.hidden && this._releaseHeld();
    window.addEventListener("blur", this._letGo);
    document.addEventListener("visibilitychange", this._hidden);
    if (this._hass) this._render();
  }

  /** Taken off the page (other dashboard, browser back). HA may put it back later. */
  disconnectedCallback() {
    window.removeEventListener("blur", this._letGo);
    document.removeEventListener("visibilitychange", this._hidden);
    this._releaseHeld();
    if (this._editing) this._editing.cancel();
    this._drag = null;
    this._signature = "";       // start clean when it comes back
  }

  // ---- Lovelace API ---------------------------------------------------------
  setConfig(config) {
    this._config = { title: "Trainer remote", ...(config || {}) };
    this._signature = "";       // force a rebuild with the new title
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 8;
  }

  static getStubConfig() {
    return { title: "Trainer remote" };
  }

  // ---- Data -----------------------------------------------------------------
  /** Every collar the integration publishes, sorted by name. */
  _collars() {
    if (!this._hass) return [];
    return Object.values(this._hass.states)
      .filter((s) => s.attributes && s.attributes.dog_collar === true && s.attributes.device_id)
      .map((s) => ({ ...s.attributes, last_sent: s.state, entity_id: s.entity_id }))
      .sort((a, b) => String(a.collar_name).localeCompare(String(b.collar_name)));
  }

  /** Every transmitter the integration publishes, sorted by name. */
  _transmitters() {
    if (!this._hass) return [];
    return Object.values(this._hass.states)
      .filter((s) => s.attributes && s.attributes.collar_transmitter === true && s.attributes.device_id)
      .map((s) => ({ ...s.attributes, online: s.state === "online", entity_id: s.entity_id }))
      .sort((a, b) => String(a.transmitter_name).localeCompare(String(b.transmitter_name)));
  }

  /**
   * Which one is selected: [it, its ID]. `list` = those available now.
   *
   * SAFETY: if the selected one is away for a moment (Home Assistant restarting,
   * the integration reloading), it stays selected and "it" is null. Showing
   * another collar instead would send the next press to the wrong dog. Only one
   * that was really deleted is replaced.
   */
  _pick(list, selected, lsKey, configured, nameOf) {
    const devices = this._hass.devices;
    const exists = (id) =>
      !!id && (list.some((x) => x.device_id === id) || !!(devices && devices[id]));
    const named = configured && list.find((x) => nameOf(x) === configured);
    const id = [selected, lsGet(lsKey), named && named.device_id, list[0] && list[0].device_id].find(exists);
    return [list.find((x) => x.device_id === id) || null, id || null];
  }

  // What was picked last is remembered per browser; separately for cards that
  // are set to start with a certain collar or transmitter.
  _lsKey(key, configured) {
    return configured ? `${key}:${configured}` : key;
  }

  /** The transmitter to send through: chosen, else remembered, else configured, else first. */
  _currentTx(txs) {
    const want = this._config.transmitter;
    const [tx, id] = this._pick(txs, this._selectedTx, this._lsKey(LS_TX_KEY, want), want, (t) => t.transmitter_name);
    this._selectedTx = id;
    return tx;
  }

  /** The collar to show; null if there is none, or if the chosen one is away. */
  _current(collars) {
    const want = this._config.collar;
    const [collar, id] = this._pick(collars, this._selected, this._lsKey(LS_KEY, want), want, (c) => c.collar_name);
    this._selected = id;
    return collar;
  }

  /** Menu entry for one that is selected but away right now. */
  _away(id) {
    const d = (this._hass.devices || {})[id];
    return { id, name: (d && (d.name_by_user || d.name)) || "?", sub: "not available right now", bad: true };
  }

  // ---- Rendering --------------------------------------------------------------
  /**
   * The DOM is rebuilt only when the collar list or the selection changes;
   * otherwise values are updated in place. That matters while a button is
   * held: rebuilding would drop the pointer capture and the "release".
   */
  _render() {
    const collars = this._collars();
    const cur = this._current(collars);
    const txs = this._transmitters();
    const tx = this._currentTx(txs);
    const sig = JSON.stringify([
      this._settings,
      this._pairing,
      this._config.show_settings,
      this._isAdmin(),
      this._config.title,
      this._config.show_transmitter,
      this._selected,
      this._selectedTx,
      collars.map((c) => [c.device_id, c.collar_name, c.remote_model, c.channel, c.shock_enabled, c.modes]),
      txs.map((t) => [t.device_id, t.transmitter_name]),
      // The settings screen is simply redrawn when something on it changes.
      this._settings && cur
        ? [cur.max_shock, cur.max_hold, cur.remote_name, cur.remote_id, tx && tx.online, tx && tx.radio]
        : 0,
    ]);
    // ...but not while you're typing in it; that redraws when you leave the field.
    if (this._settings && cur && this._typing()) return;
    if (sig !== this._signature) {
      this._signature = sig;
      this._build(collars, cur, txs, tx);
    }
    if (cur) this._update(cur, txs, tx);
  }

  _build(collars, cur, txs, tx) {
    // The buttons are about to be replaced. If one is being held, its "finger
    // up" would never arrive, so stop the repeat now.
    this._releaseHeld();
    // A tap that was meant for an open menu could now land on a button below it.
    if (this._menu) this._deafUntil = Date.now() + 400;
    this._menu = null;                        // its elements go away too
    if (this._editing) this._editing.cancel();   // (half-typed: don't store it)
    this._drag = null;
    this._cols = null;
    const root = this.shadowRoot;
    root.innerHTML = `<style>${STYLE}</style>`;
    const card = document.createElement("ha-card");
    root.appendChild(card);

    const wrap = el("div", "remote");
    card.appendChild(wrap);

    // Header
    const head = el("div", "head");
    head.appendChild(el("h2", "title", this._settings && cur ? (this._pairing ? `Pair ${cur.collar_name}` : "Settings") : this._config.title));
    wrap.appendChild(head);
    if (cur && this._isAdmin() && this._config.show_settings !== false) {
      const gear = iconButton(this._settings ? ICONS.back : ICONS.gear, this._pairing ? "Back to the settings" : this._settings ? "Back to the remote" : "Settings");
      gear.classList.add("gear");
      gear.addEventListener("click", () => {
        if (this._pairing) this._pairing = false;
        else this._settings = !this._settings;
        this._render();
        const again = this.shadowRoot.querySelector(".gear");
        if (again) again.focus();
      });
      head.appendChild(gear);
    }

    if (!cur && !this._selected) {
      wrap.appendChild(
        el(
          "p",
          "empty",
          "No collars yet. Add one on Settings → Devices & services → Dog Collar Remote, " +
            "or press its remote near the transmitter."
        )
      );
      return;
    }

    if (this._settings) {
      if (this._pairing) this._buildPairing(wrap, cur, tx);
      else this._buildSettings(wrap, cur, tx);
      return;
    }

    // Collar menu: name, with its virtual transmitter and channel under it.
    wrap.appendChild(
      this._picker({
        label: "Collar",
        items: () => {
          const all = this._collars().map((c) => ({
            id: c.device_id,
            name: c.collar_name,
            sub: `${c.remote_name || c.remote_id} · channel ${c.channel}`,
          }));
          return all.some((i) => i.id === this._selected) ? all : [this._away(this._selected), ...all];
        },
        selected: () => this._selected,
        choose: (id) => {
          this._selected = id;
          lsSet(this._lsKey(LS_KEY, this._config.collar), id);
        },
      }).box
    );
    if (!cur) {
      wrap.appendChild(
        el("p", "empty", "This collar isn't available right now: Home Assistant or the integration is starting, or it was turned off.")
      );
      return;
    }

    // Transmitter menu ("Send through"). Always shown, so you can see what
    // sends and whether it's online, unless the card says show_transmitter: false.
    this._txPicker = null;
    if (this._selectedTx && this._config.show_transmitter !== false) {
      this._txPicker = this._picker({
        label: "Send through",
        over: "Send through",
        icon: ICONS.tower,
        cls: "picker-tx",
        items: () => {
          const all = this._transmitters().map((t) => ({
            id: t.device_id,
            name: t.transmitter_name,
            // Radio chip + online / offline, e.g. "SX127x · online"
            sub: [t.radio, t.online ? "online" : "offline"].filter(Boolean).join(" · "),
            bad: !t.online,
          }));
          return all.some((i) => i.id === this._selectedTx) ? all : [this._away(this._selectedTx), ...all];
        },
        selected: () => this._selectedTx,
        choose: (id) => {
          this._selectedTx = id;
          lsSet(this._lsKey(LS_TX_KEY, this._config.transmitter), id);
        },
      });
      wrap.appendChild(this._txPicker.box);
    }

    // One column per command this collar has
    const modes = modesOf(cur);
    const grid = el("div", "grid");
    grid.style.setProperty("--cols", modes.length);
    grid.dataset.n = modes.length;
    wrap.appendChild(grid);
    this._cols = {};
    modes.forEach((m) => {
      const col = el("div", `col col-${m.key}`);
      col.style.setProperty("--c", m.color);
      col.style.setProperty("--ink", m.ink);
      col.style.setProperty("--btn-ink", m.btnInk);

      col.appendChild(el("div", "col-label", m.label));

      // A command without a level (e.g. Light): no dial, only its button.
      const levelled = !cur.level_max || m.key in cur.level_max;
      if (!levelled) col.classList.add("no-level");
      const dial = el("div", "dial");
      const face = el("div", "dial-face");
      // The middle is a button: tap it to type a number.
      const center = el("button", "dial-center");
      center.type = "button";
      const num = el("span", "dial-num", "–");
      const of = el("span", "dial-of", "");
      center.appendChild(num);
      center.appendChild(of);
      face.appendChild(center);
      const knob = el("div", "knob");
      knob.appendChild(el("div", "knob-dot"));
      dial.appendChild(face);
      dial.appendChild(knob);
      col.appendChild(dial);
      if (levelled) {
        this._wireDial(dial, m);
        center.addEventListener("click", () => this._typeLevel(face, center, m));
      }

      const steps = el("div", "steps");
      const minus = el("button", "step", "−");
      minus.setAttribute("aria-label", `Lower ${m.label} level`);
      const plus = el("button", "step", "+");
      plus.setAttribute("aria-label", `Raise ${m.label} level`);
      minus.addEventListener("click", () => this._nudge(m.key, -1));
      plus.addEventListener("click", () => this._nudge(m.key, +1));
      steps.appendChild(minus);
      steps.appendChild(plus);
      col.appendChild(steps);

      const locked = m.key === "shock" && !cur.shock_enabled;
      const big = el("button", locked ? "big locked" : "big");
      if (locked) {
        big.disabled = true;
        big.setAttribute("aria-label", "Shock is locked for this collar");
        big.appendChild(svg(ICONS.lock, 26));
        big.appendChild(el("span", "big-sub", "locked"));
      } else {
        big.setAttribute("aria-label", `${m.label}: press to send, hold to repeat`);
        big.appendChild(svg(ICONS[m.key], 32));
        this._wireHold(big, m.key);
      }
      col.appendChild(big);

      grid.appendChild(col);
      this._cols[m.key] = { dial, knob, center, num, of, minus, plus, big };
    });

    wrap.appendChild(
      el("p", "hint", "Press = send once · Hold = keeps repeating until you let go \u00b7 Drag a ring or tap its number to set a level")
    );

    const stop = el("button", "stop", "STOP");
    // On touching it, not on letting go: quicker, and it also works with a
    // second finger while another button is held. ("click": keyboard and such.)
    let stopped = 0;
    const doStop = () => {
      stopped = Date.now();
      this._releaseHeld();
      this._call("stop", {});
    };
    stop.addEventListener("pointerdown", (ev) => ev.button > 0 || doStop());
    stop.addEventListener("click", () => Date.now() - stopped > 1000 && doStop());
    wrap.appendChild(stop);

    this._err = el("p", "err", this._errText);
    this._err.setAttribute("role", "status");
    wrap.appendChild(this._err);

    const foot = el("div", "foot");
    this._lastEl = el("span", "last", "");
    this._limitEl = el("span", "limit", "");
    foot.appendChild(this._lastEl);
    foot.appendChild(this._limitEl);
    wrap.appendChild(foot);
  }

  /**
   * One of the card's own menus: a two-line button that opens a list under it.
   *
   *   opts.label     name for screen readers
   *   opts.over      small caption above the name (optional)
   *   opts.icon/cls  icon and extra CSS class (optional)
   *   opts.items()   -> [{id, name, sub, bad}]   (bad = show `sub` in red)
   *   opts.selected() -> id of the current one
   *   opts.choose(id) remember a new choice; the card redraws afterwards
   *
   * Works by touch, mouse and keyboard (arrows, Home/End, Enter/Space, Esc),
   * following the usual "listbox" pattern for screen readers.
   *
   * SAFETY: while a list is open, a see-through sheet covers the card, so
   * tapping beside the list only closes it and can never land on Shock or
   * another command. STOP stays above the sheet and always works.
   */
  _picker(opts) {
    const box = el("div", `picker-wrap ${opts.cls || ""}`);
    const btn = el("button", "picker");
    btn.type = "button";
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    if (opts.icon) btn.appendChild(svg(opts.icon, 20, "picker-icon"));
    const text = el("span", "picker-text");
    if (opts.over) text.appendChild(el("span", "picker-over", opts.over));
    const name = el("span", "picker-name", "");
    const sub = el("span", "picker-sub", "");
    text.appendChild(name);
    text.appendChild(sub);
    btn.appendChild(text);
    btn.appendChild(svg(ICONS.chevron, 20, "picker-chev"));
    box.appendChild(btn);

    let list = null;      // the open list, else null
    let sheet = null;     // the see-through sheet behind it
    let rows = [];        // [{item, row, sub}]
    let active = 0;       // highlighted row

    // Button text = the current choice.
    const refresh = () => {
      const items = opts.items();
      const cur = items.find((i) => i.id === opts.selected()) || items[0];
      if (cur) {
        name.textContent = cur.name;
        sub.textContent = cur.sub;
        sub.classList.toggle("offline", !!cur.bad);
        btn.setAttribute("aria-label", `${opts.label}: ${cur.name}, ${cur.sub}`);
      }
      // Keep an open list's second lines current as well.
      rows.forEach((r) => {
        const now = items.find((i) => i.id === r.item.id);
        if (!now) return;
        r.sub.textContent = now.sub;
        r.sub.classList.toggle("offline", !!now.bad);
      });
    };

    const highlight = (i) => {
      active = Math.max(0, Math.min(i, rows.length - 1));
      rows.forEach((r, n) => r.row.classList.toggle("active", n === active));
      const r = rows[active];
      if (!r) return;
      list.setAttribute("aria-activedescendant", r.row.id);
      if (r.row.scrollIntoView) r.row.scrollIntoView({ block: "nearest" });
    };

    const close = (refocus) => {
      if (!list) return;
      list.remove();
      sheet.remove();
      list = sheet = null;
      rows = [];
      btn.setAttribute("aria-expanded", "false");
      box.classList.remove("open");
      this._menu = null;
      if (refocus) btn.focus();
    };

    const pick = (item) => {
      const changed = item.id !== opts.selected();
      close(true);
      if (!changed) return;
      opts.choose(item.id);
      this._render();                          // redraws the card...
      const again = this.shadowRoot.querySelector(`[data-menu="${opts.label}"]`);
      if (again) again.focus();                // ...so put the focus back
    };

    const open = () => {
      if (this._menu) this._menu.close(false); // only one menu at a time
      sheet = el("div", "sheet");
      // "click", not "pointerdown": the sheet must still be there when the
      // finger lifts, or that tap could reach the button underneath.
      sheet.addEventListener("click", () => close(true));
      list = el("div", "menu");
      list.setAttribute("role", "listbox");
      list.setAttribute("aria-label", opts.label);
      list.tabIndex = -1;
      rows = opts.items().map((item, i) => {
        const row = el("div", "option");
        row.id = `opt-${opts.label.replace(/\W/g, "")}-${i}`;
        row.setAttribute("role", "option");
        const on = item.id === opts.selected();
        row.setAttribute("aria-selected", String(on));
        const t = el("span", "picker-text");
        t.appendChild(el("span", "option-name", item.name));
        const s2 = el("span", item.bad ? "picker-sub offline" : "picker-sub", item.sub);
        t.appendChild(s2);
        row.appendChild(t);
        if (on) row.appendChild(svg(ICONS.check, 20, "option-check"));
        row.addEventListener("click", () => pick(item));
        row.addEventListener("pointermove", () => highlight(i));
        list.appendChild(row);
        return { item, row, sub: s2 };
      });
      list.addEventListener("keydown", (e) => {
        const act = {
          ArrowDown: () => highlight(active + 1),
          ArrowUp: () => highlight(active - 1),
          Home: () => highlight(0),
          End: () => highlight(rows.length - 1),
          Enter: () => pick(rows[active].item),
          " ": () => pick(rows[active].item),
          Escape: () => close(true),
        }[e.key];
        if (e.key === "Tab") close(true);      // carry on from the button
        if (!act) return;
        e.preventDefault();
        e.stopPropagation();                   // e.g. Esc shouldn't close a dialog too
        act();
      });
      box.appendChild(sheet);
      box.appendChild(list);
      box.classList.add("open");
      btn.setAttribute("aria-expanded", "true");
      this._menu = { close };
      highlight(Math.max(0, rows.findIndex((r) => r.item.id === opts.selected())));
      list.focus({ preventScroll: true });
    };

    btn.dataset.menu = opts.label;
    btn.addEventListener("click", () => (list ? close(true) : open()));
    btn.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      if (!list) open();
    });
    refresh();
    return { box, refresh };
  }

  /** Refresh numbers, rings and footer without touching the DOM structure. */
  _update(cur, txs, tx) {
    if (!this._cols) return;
    // Radio chip + online / offline, kept live (they change without a rebuild).
    if (this._txPicker) this._txPicker.refresh();
    modesOf(cur).forEach((m) => {
      const c = this._cols[m.key];
      if (!c || (cur.level_max && !(m.key in cur.level_max))) return;   // no level
      const max = (cur.level_max && cur.level_max[m.key]) || 1;
      const key = `${cur.device_id}|${m.key}`;
      const pend = this._pending[key];
      // Confirmed, or the limit changed under it: show what HA says.
      if (pend && (pend.level === (cur.levels || {})[m.key] || pend.max !== max)) delete this._pending[key];
      const level = this._level(cur, m.key);
      c.num.textContent = String(level);
      c.of.textContent = `of ${max}`;
      const deg = Math.round((level / max) * 360);
      c.dial.style.background = `conic-gradient(var(--c) 0deg ${deg}deg, #374151 ${deg}deg 360deg)`;
      c.knob.style.transform = `rotate(${deg}deg)`;
      c.center.setAttribute("aria-label", `${m.label} level ${level} of ${max}. Tap to type a number`);
      c.minus.disabled = level <= 1;
      c.plus.disabled = level >= max;
    });

    const when = cur.last_sent_at ? new Date(cur.last_sent_at) : null;
    const sent = cur.last_sent && !["unknown", "unavailable"].includes(cur.last_sent);
    const via = txs && txs.length > 1 && cur.last_transmitter ? ` via ${cur.last_transmitter}` : "";
    this._lastEl.textContent = sent
      ? `Last sent: ${cur.last_sent} → ${cur.collar_name}${via}${when ? " · " + when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : ""}`
      : "Nothing sent yet";
    this._limitEl.textContent = !this._cols.shock
      ? ""
      : cur.shock_enabled ? `Shock max ${cur.max_shock}` : "Shock locked";
  }

  // ---- Actions ----------------------------------------------------------------
  /** The level a dial shows: being dragged, else just set, else what HA says. */
  _level(cur, mode) {
    const max = (cur.level_max && cur.level_max[mode]) || 1;
    const pend = this._pending[`${cur.device_id}|${mode}`];
    const level =
      this._drag && this._drag.mode === mode && this._drag.collar === cur.device_id
        ? this._drag.level
        : pend && pend.max === max
          ? pend.level
          : (cur.levels && cur.levels[mode]) ?? 1;
    return Math.max(1, Math.min(level, max));
  }

  /** Redraw the numbers and rings now, without waiting for HA. */
  _refresh() {
    const txs = this._transmitters();
    const cur = this._current(this._collars());
    if (cur) this._update(cur, txs, this._currentTx(txs));
  }

  /** − / + on a dial. */
  _nudge(mode, delta) {
    const cur = this._current(this._collars());
    if (cur) this._setLevel(mode, this._level(cur, mode) + delta);
  }

  /** Set a dial: show it at once, and store it in the collar's level entity. */
  _setLevel(mode, level) {
    const cur = this._current(this._collars());
    if (!cur) return false;
    const ent = cur.level_entities && cur.level_entities[mode];
    if (!ent) {
      this._showError({ message: "This level can't be set: its entity is missing or turned off" });
      return false;
    }
    const max = (cur.level_max && cur.level_max[mode]) || 1;
    const next = Math.max(1, Math.min(level, max));
    if (next !== this._level(cur, mode)) {
      // A held command repeats at its old level: don't let it go on.
      if (this._held && this._held.mode === mode) this._releaseHeld();
      const key = `${cur.device_id}|${mode}`;
      const pend = (this._pending[key] = { level: next, max });
      const settle = () => {
        if (this._pending[key] === pend) delete this._pending[key];
        this._refresh();
      };
      this._hass.callService("number", "set_value", { entity_id: ent, value: next }).then(
        () => setTimeout(settle, 2000),      // by then HA has reported the real one
        (e) => {
          this._showError(e);
          settle();                          // not stored: show the real one again
        }
      );
    }
    this._refresh();
    return true;
  }

  /**
   * Turn a dial by dragging its handle, or tap a spot on the ring. With a mouse
   * the ring can be dragged anywhere; on a touch screen only the handle, because
   * a swipe over the ring is meant to scroll the page. Only sets the level:
   * nothing is sent to the collar.
   *
   * The full circle is 1..max, clockwise from the top. Going past the top stops
   * at the end, so the level can't jump from 1 to max (or back).
   */
  _wireDial(dial, m) {
    let angle = 0;           // of the finger, counted on past 360 or below 0
    let last = 0;            // previous raw angle
    let max = 1;
    const raw = (ev) => {
      const b = dial.getBoundingClientRect();
      const x = ev.clientX - (b.left + b.width / 2);
      const y = ev.clientY - (b.top + b.height / 2);
      return ((Math.atan2(x, -y) * 180) / Math.PI + 360) % 360;
    };
    const turn = (from, to) => ((to - from + 540) % 360) - 180;      // shortest way, -180..180
    let tap = null;          // a touch on the ring beside the handle: {id, x, y}
    const onRing = (ev) => {
      const b = dial.getBoundingClientRect();
      const x = ev.clientX - (b.left + b.width / 2);
      const y = ev.clientY - (b.top + b.height / 2);
      return Math.hypot(x, y) >= b.width * 0.35;       // (not the face around the number)
    };
    const show = () => {
      this._drag.level = Math.max(1, Math.min(max, Math.round((angle / 360) * max)));
      this._refresh();
    };
    dial.addEventListener("pointerdown", (ev) => {
      const handle = ev.target.classList.contains("knob-dot");
      if (this._drag || ev.button > 0 || !(handle || onRing(ev))) return;
      const cur = this._current(this._collars());
      if (!cur) return;
      if (ev.pointerType === "touch" && !handle) {
        tap = { id: ev.pointerId, x: ev.clientX, y: ev.clientY };
        return;
      }
      ev.preventDefault();
      if (this._editing) this._editing.cancel();
      try {
        dial.setPointerCapture(ev.pointerId);
      } catch (e) {
        /* ignore */
      }
      max = (cur.level_max && cur.level_max[m.key]) || 1;
      const level = this._level(cur, m.key);
      const now = (level / max) * 360;
      last = raw(ev);
      // Near the knob: take hold of it where it is. Elsewhere: jump there.
      const off = turn(now % 360, last);
      const grab = handle || Math.abs(off) < 25;
      angle = grab ? now : last;
      this._drag = { mode: m.key, level, id: ev.pointerId, collar: cur.device_id };
      if (!grab) show();
    });
    dial.addEventListener("pointermove", (ev) => {
      if (!this._drag || this._drag.mode !== m.key || this._drag.id !== ev.pointerId) return;
      const a = raw(ev);
      angle += turn(last, a);
      last = a;
      show();
    });
    const end = (keep) => (ev) => {
      if (!this._drag || this._drag.mode !== m.key || this._drag.id !== ev.pointerId) return;
      const level = this._drag.level;
      this._drag = null;
      if (keep) this._setLevel(m.key, level);
      else this._refresh();                  // interrupted: back to what it was
    };
    dial.addEventListener("pointerup", (ev) => {
      if (tap && tap.id === ev.pointerId) {
        const still = Math.hypot(ev.clientX - tap.x, ev.clientY - tap.y) < 8;
        tap = null;
        const cur = this._current(this._collars());
        if (still && cur) {
          if (this._editing) this._editing.cancel();
          const top = (cur.level_max && cur.level_max[m.key]) || 1;
          this._setLevel(m.key, Math.round((raw(ev) / 360) * top));
        }
      }
      end(true)(ev);
    });
    dial.addEventListener("pointercancel", (ev) => {
      tap = null;                            // it became a scroll
      end(false)(ev);
    });
    dial.addEventListener("lostpointercapture", end(false));
  }

  /** Tapped the number in a dial: type one. Enter or tapping away sets it, Esc doesn't. */
  _typeLevel(face, center, m) {
    const cur = this._current(this._collars());
    if (!cur || this._drag) return;
    if (this._editing) this._editing.commit();
    const max = (cur.level_max && cur.level_max[m.key]) || 1;
    const input = document.createElement("input");
    input.className = "dial-input";
    input.type = "text";                     // ("number" has spinners and can't select)
    input.inputMode = "numeric";
    input.maxLength = String(max).length;
    input.value = String(this._level(cur, m.key));
    input.setAttribute("aria-label", `${m.label} level, 1 to ${max}`);
    let open = true;
    /** Returns false if what was typed can't be used. */
    const close = (keep) => {
      if (!open) return true;
      open = false;
      this._editing = null;
      const typed = input.value.trim();
      input.remove();
      center.style.display = "";
      if (!keep) return true;
      const n = /^\d+$/.test(typed) ? Number(typed) : 0;
      if (n < 1 || n > max) {
        this._showError({ message: `${m.label} goes from 1 to ${max}` });
        return false;
      }
      return this._setLevel(m.key, n);
    };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();                   // not HA's keyboard shortcuts
      if (e.key === "Enter" || e.key === "Escape") {
        e.preventDefault();
        close(e.key === "Enter");
        center.focus();
      }
    });
    input.addEventListener("blur", () => close(true));
    this._editing = { mode: m.key, commit: () => close(true), cancel: () => close(false) };
    center.style.display = "none";
    face.appendChild(input);
    input.focus();
    input.select();
  }

  // ---- Settings screen --------------------------------------------------------
  _isAdmin() {
    return !!(this._hass && this._hass.user && this._hass.user.is_admin);
  }

  /** Is a field of the settings screen being typed in? */
  _typing() {
    const a = this.shadowRoot.activeElement;
    return !!(a && a.matches && a.matches("input[type=number]"));
  }

  /** Open a page of Home Assistant itself. */
  _go(path) {
    window.history.pushState(null, "", path);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  /**
   * Program a physical collar to the ID and channel this collar has here: how
   * to get it into pairing mode, and a button that sends Vibrate.
   */
  _buildPairing(wrap, cur, tx) {
    const box = el("section", "set");
    box.appendChild(
      el("p", "pair-text", `This programs a ${cur.remote_model} collar to remote ID ${cur.remote_id}, channel ${cur.channel}.`)
    );
    if (cur.pair_picture) {
      // An animation of the steps (the steps below say the same in words).
      const pic = el("img", "pair-pic");
      pic.src = cur.pair_picture;
      pic.alt = "Animation of the steps below";
      pic.addEventListener("error", () => pic.remove());
      box.appendChild(pic);
    }
    const list = el("ol", "pair-steps");
    [
      "Take the collar off the dog and keep it near the transmitter.",
      ...cur.pair_steps,
      "Press Pair. The collar vibrates when it has taken the new settings.",
    ].forEach((t) => list.appendChild(el("li", "", t)));
    box.appendChild(list);
    const pair = el("button", "pair-btn", "Pair");
    pair.type = "button";
    const result = el("p", "pair-text", "");
    result.setAttribute("role", "status");
    pair.addEventListener("click", () => {
      if (this.preview || pair.disabled) return;
      if (this._hass.connected === false) {
        this._showError({ message: "No connection to Home Assistant" });
        return;
      }
      const data = { collar: cur.device_id };
      if (tx) data.transmitter = tx.device_id;
      pair.disabled = true;
      pair.textContent = "Sending…";
      result.textContent = "";
      this._hass
        .callService("dog_collar_remote", "pair", data)
        .then(
          () => (result.textContent = `Sent. Did the collar vibrate? Then it's done. If not: ${cur.pair_tip || "do the steps again."}`),
          (e) => this._showError(e)
        )
        .then(() => {
          pair.disabled = false;
          pair.textContent = "Pair";
        });
    });
    box.appendChild(pair);
    box.appendChild(result);
    wrap.appendChild(box);

    const other = el("section", "set");
    other.appendChild(
      el("p", "pair-text", "For another channel, go back and change Channel first. For another remote ID, use Add, then Pair, on the integration page.")
    );
    const row = el("div", "set-links");
    const go = el("button", "link", "Open the integration page");
    go.type = "button";
    go.addEventListener("click", () => this._go("/config/integrations/integration/dog_collar_remote"));
    row.appendChild(go);
    other.appendChild(row);
    wrap.appendChild(other);
    this._err = el("p", "err", this._errText);
    this._err.setAttribute("role", "status");
    wrap.appendChild(this._err);
  }

  /** The collar, its virtual transmitter, and the physical transmitter. */
  _buildSettings(wrap, cur, tx) {
    const ents = cur.setting_entities || {};
    const set = (domain, service, entity_id, data) =>
      this._hass
        .callService(domain, service, { entity_id, ...data })
        .catch((e) => {
          this._showError(e);
          this._signature = "";              // put the real values back
        })
        .then(() => this._render());

    const section = (kind, name, details, links) => {
      const box = el("section", "set");
      box.appendChild(el("div", "picker-over", kind));
      box.appendChild(el("div", "set-name", name));
      if (details) box.appendChild(el("div", "picker-sub", details));
      const fields = el("div", "set-fields");
      box.appendChild(fields);
      const row = el("div", "set-links");
      links.forEach(([label, id]) => {
        if (!id) return;
        const b = el("button", "link");
        b.type = "button";
        b.appendChild(el("span", "", label));
        b.appendChild(svg(ICONS.open, 16));
        b.addEventListener("click", () => this._go(`/config/devices/device/${id}`));
        row.appendChild(b);
      });
      box.appendChild(row);
      wrap.appendChild(box);
      return fields;
    };
    const field = (fields, label, control) => {
      const row = el("label", "field");
      row.appendChild(el("span", "field-label", label));
      row.appendChild(control);
      fields.appendChild(row);
    };
    const number = (role, value, step) => {
      const st = this._hass.states[ents[role]];
      const input = document.createElement("input");
      input.type = "number";
      input.className = "field-input";
      input.min = st ? st.attributes.min : 0;
      input.max = st ? st.attributes.max : 99;
      input.step = step;
      input.value = value;
      input.addEventListener("keydown", (e) => {
        e.stopPropagation();
        if (e.key === "Enter") input.blur();
      });
      input.addEventListener("blur", () => {
        const n = Number(input.value);
        if (input.value === "" || !input.checkValidity()) {
          this._showError({ message: `Choose ${input.min} to ${input.max}` });
          input.value = value;
        } else if (n !== value) {
          set("number", "set_value", ents[role], { value: n });
          return;
        }
        this._render();                      // catch up with what changed meanwhile
      });
      return input;
    };

    // ---- The collar
    const c = section("Collar", cur.collar_name, "", [["Open collar", cur.device_id]]);
    if (ents.shock_enabled) {
      const box = document.createElement("input");
      box.type = "checkbox";
      box.className = "toggle";
      box.checked = !!cur.shock_enabled;
      box.addEventListener("change", () =>
        set("switch", box.checked ? "turn_on" : "turn_off", ents.shock_enabled, {})
      );
      field(c, "Allow shock", box);
    }
    if (ents.max_shock) field(c, "Max shock level", number("max_shock", cur.max_shock, 1));
    if (ents.max_hold) field(c, "Longest hold (seconds)", number("max_hold", cur.max_hold, 0.5));
    const ch = this._hass.states[ents.channel];
    if (ch && ch.attributes.options) {
      const sel = document.createElement("select");
      sel.className = "field-input";
      ch.attributes.options.forEach((o) => {
        const opt = el("option", "", o);
        opt.value = o;
        opt.selected = o === String(cur.channel);
        sel.appendChild(opt);
      });
      sel.addEventListener("change", () =>
        set("select", "select_option", ents.channel, { option: sel.value }).then(() => {
          // Refused (taken by another collar): show the real one again.
          const now = this._current(this._collars());
          if (now) sel.value = String(now.channel);
        })
      );
      field(c, "Channel", sel);
    }

    if (cur.pair_steps) {
      const b = el("button", "link", "Pair this collar…");
      b.type = "button";
      b.addEventListener("click", () => {
        this._pairing = true;
        this._render();
      });
      const row = el("div", "set-links");
      row.appendChild(b);
      c.appendChild(row);
    }

    // ---- Its virtual transmitter
    const model = cur.remote_model && cur.remote_model !== cur.remote_name ? `${cur.remote_model} · ` : "";
    section("Virtual transmitter", cur.remote_name || "", `${model}remote ID ${cur.remote_id}`, [
      ["Open virtual transmitter", cur.remote_device_id],
    ]);

    // ---- The physical one that sends
    if (tx) {
      section(
        "Physical transmitter",
        tx.transmitter_name,
        [tx.radio, tx.online ? "online" : "offline"].filter(Boolean).join(" · "),
        [
          ["Open transmitter", tx.device_id],
          ["Open in ESPHome", tx.esphome_device_id],
        ]
      );
    }
    this._err = el("p", "err", this._errText);
    this._err.setAttribute("role", "status");
    wrap.appendChild(this._err);
  }

  /**
   * Press-and-hold like the real remote:
   *   pointer DOWN  -> dog_collar_remote.press(hold: true)  (sends now, then repeats)
   *   pointer UP / leaves / cancelled -> dog_collar_remote.release
   * A quick tap is DOWN+UP before the first repeat = exactly one packet.
   * Keyboard: Space/Enter down/up does the same.
   */
  _wireHold(btn, mode) {
    let handled = 0;          // when a pointer or key last did something here
    const down = (ev) => {
      if (this._held || ev.button > 0) return;       // (not the right mouse button)
      handled = Date.now();
      if (ev.pointerId !== undefined) {
        try {
          btn.setPointerCapture(ev.pointerId);
        } catch (e) {
          /* ignore */
        }
      }
      ev.preventDefault();
      const cur = this._ready(mode);
      if (!cur) return;
      const tx = this._currentTx(this._transmitters());
      btn.classList.add("pressed");
      // Remember WHICH transmitter is repeating, so the release goes to it
      // even if the dropdown is changed while the button is held.
      this._held = { deviceId: cur.device_id, txId: tx ? tx.device_id : null, mode, btn };
      this._press(cur, mode, true);
    };
    const up = () => {
      handled = Date.now();
      if (this._held && this._held.btn === btn) this._releaseHeld();
    };
    btn.addEventListener("pointerdown", down);
    btn.addEventListener("pointerup", up);
    btn.addEventListener("pointercancel", up);
    btn.addEventListener("lostpointercapture", up);
    // The left button went up while another one is still down.
    btn.addEventListener("pointermove", (e) => e.pointerType === "mouse" && !(e.buttons & 1) && up());
    btn.addEventListener("blur", up);
    btn.addEventListener("contextmenu", (e) => e.preventDefault()); // no long-press menu
    btn.addEventListener("keydown", (e) => {
      if ((e.key === " " || e.key === "Enter") && !e.repeat) down(e);
    });
    btn.addEventListener("keyup", (e) => {
      if (e.key === " " || e.key === "Enter") up();
    });
    // Only a "click", without touching or a key: a screen reader or voice
    // control. Send once.
    btn.addEventListener("click", () => {
      if (this._held || Date.now() - handled < 1000) return;
      const cur = this._ready(mode);
      if (cur) this._press(cur, mode, false);
    });
  }

  /** The collar, if a command may be sent now; else null (and it says why). */
  _ready(mode) {
    if (this.preview || Date.now() < this._deafUntil) return null;
    if (this._hass.connected === false) {
      // It would be sent after reconnecting, when nobody expects it any more.
      this._showError({ message: "No connection to Home Assistant" });
      return null;
    }
    // A number still being typed counts, if it is a valid one.
    if (this._editing && !this._editing.commit()) return null;
    const cur = this._current(this._collars());
    if (!cur) return null;
    if (this._selectedTx && !this._currentTx(this._transmitters())) {
      this._showError({ message: "The selected transmitter isn't available" });
      return null;
    }
    return cur;
  }

  _press(cur, mode, hold) {
    // The level goes along, so what the dial shows is what is sent, even if it
    // was changed a moment ago.
    const data = { mode, hold };
    if (cur.level_max && mode in cur.level_max) data.level = this._level(cur, mode);
    this._call("press", data);
  }

  /** Stop repeating, if a button is being held: tell the transmitter that sends. */
  _releaseHeld() {
    if (!this._held) return;
    const held = this._held;
    this._held = null;
    held.btn.classList.remove("pressed");
    const data = { collar: held.deviceId };
    if (held.txId) data.transmitter = held.txId;
    this._hass
      .callService("dog_collar_remote", "release", data)
      .catch((e) => this._showError(e));
  }

  /** Call dog_collar_remote.<service> for the selected collar, through the selected transmitter. */
  _call(service, data) {
    const cur = this._current(this._collars());
    if (!cur) return;
    const tx = this._currentTx(this._transmitters());
    const payload = { collar: cur.device_id, ...data };
    if (tx) payload.transmitter = tx.device_id;
    this._hass
      .callService("dog_collar_remote", service, payload)
      .catch((e) => this._showError(e));
  }

  _showError(e) {
    this._errText = (e && e.message) || String(e);      // (kept if the card is redrawn)
    if (this._err) this._err.textContent = this._errText;
    clearTimeout(this._errorTimer);
    this._errorTimer = setTimeout(() => {
      this._errText = "";
      if (this._err) this._err.textContent = "";
    }, 6000);
  }
}

// ---- Small DOM helpers ----------------------------------------------------------
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function iconButton(icon, label) {
  const b = el("button", "icon-btn");
  b.type = "button";
  b.setAttribute("aria-label", label);
  b.title = label;
  b.appendChild(svg(icon, 22));
  return b;
}

function svg(inner, size, cls) {
  const wrap = document.createElement("span");
  wrap.className = cls || "icon";
  wrap.setAttribute("aria-hidden", "true");
  wrap.innerHTML =
    `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" ` +
    `stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${inner}</svg>`;
  return wrap;
}

// ---- Look (dark remote, layout E) ------------------------------------------------
const STYLE = `
  :host { display: block; }
  ha-card { background: transparent; box-shadow: none; border: none; }
  .remote {
    background: #1E2630; color: #F3F5F7; border-radius: 28px; padding: 22px;
    display: flex; flex-direction: column; gap: 18px;
    font-family: var(--paper-font-body1_-_font-family, Inter, system-ui, sans-serif);
  }
  .head { display: flex; align-items: center; }
  .title { margin: 0; font-size: 18px; font-weight: 600; flex: 1; }
  .empty { margin: 0; color: #CBD2D9; font-size: 14px; line-height: 1.5; }

  /* The card's own menus: a button, and a list that opens under it. */
  .picker-wrap { position: relative; }
  .picker {
    width: 100%; display: flex; align-items: center; gap: 12px; text-align: left;
    min-height: 64px; padding: 10px 16px; box-sizing: border-box;
    border: 1px solid #3B4654; border-radius: 16px; background: #2B3440; cursor: pointer;
    color: inherit; font: inherit; -webkit-tap-highlight-color: transparent;
  }
  .picker:hover { background: #313B48; }
  .picker-wrap.open .picker { position: relative; z-index: 3; border-color: #93C5FD; }
  .picker-wrap.open .picker-chev { transform: rotate(180deg); }
  .menu {
    position: absolute; z-index: 4; left: 0; right: 0; top: calc(100% + 6px);
    max-height: 296px; overflow-y: auto; overscroll-behavior: contain;
    padding: 6px; box-sizing: border-box; outline: none;
    background: #2B3440; border: 1px solid #4B5563; border-radius: 16px;
    box-shadow: 0 12px 32px rgba(0, 0, 0, 0.55);
  }
  .option {
    display: flex; align-items: center; gap: 12px; min-height: 52px;
    padding: 8px 12px; box-sizing: border-box; border-radius: 11px; cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  .option.active { background: #3B4654; }
  .option-name { font-size: 16px; font-weight: 600; overflow-wrap: anywhere; }
  .option-check { color: #5EEAD4; display: flex; }
  /* See-through sheet behind an open menu: a tap beside it only closes it. */
  .sheet { position: fixed; inset: 0; z-index: 2; }
  .picker-text { flex: 1; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .picker-name { font-size: 17px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .picker-sub { font-size: 13px; color: #CBD2D9; }
  .picker-chev { color: #CBD2D9; display: flex; transition: transform 120ms ease; }
  .picker-icon { color: #CBD2D9; display: flex; }
  .picker-over { font-size: 11px; color: #9AA4AF; text-transform: uppercase; letter-spacing: 0.06em; }
  .picker-tx .picker-name { font-size: 15px; }
  .picker-sub.offline { color: #FCA5A5; }

  .grid { display: grid; grid-template-columns: repeat(var(--cols, 3), minmax(0, 1fr)); gap: 10px; }
  .col { display: flex; flex-direction: column; align-items: center; gap: 10px; }
  .col-label { font-size: 13px; font-weight: 600; color: var(--ink); }
  .dial {
    position: relative; width: 104px; max-width: 100%; aspect-ratio: 1; border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    background: #374151; cursor: grab; touch-action: pan-y;
    user-select: none; -webkit-user-select: none; -webkit-touch-callout: none;
  }
  .dial:active { cursor: grabbing; }
  .dial-face {
    width: 76%; aspect-ratio: 1; border-radius: 50%; background: #1E2630;
    display: flex; align-items: center; justify-content: center;
  }
  .dial-center {
    width: 84%; aspect-ratio: 1; padding: 0; border: none; border-radius: 50%; background: none;
    color: inherit; font: inherit; cursor: text; touch-action: manipulation;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    -webkit-tap-highlight-color: transparent;
  }
  .dial-center:hover { background: #2B3440; }
  .dial-num { font-size: 28px; font-weight: 700; line-height: 1; }
  .dial-of { font-size: 11px; color: #CBD2D9; }
  .dial-input {
    width: 76%; box-sizing: border-box; padding: 4px 0; text-align: center;
    font: inherit; font-size: 24px; font-weight: 700; color: #F3F5F7;
    background: #2B3440; border: 2px solid var(--c); border-radius: 10px; outline: none;
  }
  /* The handle at the end of the ring; the whole box turns around the middle. */
  .knob { position: absolute; inset: 0; pointer-events: none; }
  .knob-dot {
    position: absolute; left: 50%; top: 6%; width: 18px; height: 18px;
    transform: translate(-50%, -50%); border-radius: 50%; box-sizing: border-box;
    background: #F3F5F7; border: 3px solid var(--c); box-shadow: 0 1px 4px rgba(0, 0, 0, 0.5);
    pointer-events: auto; touch-action: none;
  }
  .knob-dot::after { content: ""; position: absolute; inset: -14px; border-radius: 50%; }  /* easier to grab */
  /* No level to set: the space stays (the buttons line up), the dial doesn't. */
  .no-level .dial, .no-level .steps { visibility: hidden; }
  .grid[data-n="4"] { gap: 6px; }
  .grid[data-n="4"] .step { max-width: 34px; border-radius: 17px; }
  .grid[data-n="4"] .steps { gap: 4px; }
  .grid[data-n="4"] .dial-num { font-size: 20px; }
  .grid[data-n="4"] .dial-input { font-size: 16px; }
  .grid[data-n="4"] .knob-dot { width: 15px; height: 15px; }
  .grid[data-n="4"] .big { width: 72px; }
  .steps { display: flex; gap: 8px; width: 100%; justify-content: center; }
  .step {
    flex: 1; min-width: 0; max-width: 44px; height: 44px; padding: 0; border-radius: 22px; border: 1px solid #4B5563;
    background: #2B3440; color: #F3F5F7; font-size: 20px; cursor: pointer;
  }
  .step:disabled { opacity: 0.35; cursor: default; }
  .big {
    width: 88px; max-width: 100%; aspect-ratio: 1; padding: 0; border-radius: 50%; border: none;
    background: var(--c); color: var(--btn-ink); cursor: pointer;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    touch-action: none; user-select: none; -webkit-user-select: none;
    -webkit-touch-callout: none; transition: transform 80ms ease, filter 80ms ease;
  }
  .col-shock .big:not(.locked) { background: #3A2A12; border: 3px solid var(--c); }
  .big.pressed { transform: scale(0.92); filter: brightness(1.2); }
  .big.locked {
    background: transparent; border: 2px dashed #4B5563; color: #9AA4AF; cursor: not-allowed;
  }
  .big-sub { font-size: 11px; }
  .icon { display: flex; }
  button:focus-visible { outline: 2px solid #93C5FD; outline-offset: 2px; }

  .icon-btn {
    width: 44px; height: 44px; margin: -10px -10px -10px 0; border: none; border-radius: 50%;
    background: none; color: #CBD2D9; cursor: pointer;
    display: flex; align-items: center; justify-content: center;
  }
  .icon-btn:hover { background: #2B3440; }

  /* Settings screen */
  .set {
    display: flex; flex-direction: column; gap: 4px; padding: 14px 16px;
    border: 1px solid #3B4654; border-radius: 16px; background: #2B3440;
  }
  .pair-text { margin: 0; font-size: 15px; line-height: 1.45; }
  .pair-pic { display: block; width: 100%; aspect-ratio: 480 / 344; border-radius: 12px; margin: 10px 0; }
  .pair-steps { margin: 8px 0; padding-left: 22px; font-size: 15px; line-height: 1.45; }
  .pair-steps li { margin: 6px 0; }
  .pair-btn {
    min-height: 52px; margin: 6px 0; border: none; border-radius: 14px; background: #A78BFA;
    color: #1E1B2E; font: inherit; font-size: 17px; font-weight: 700; cursor: pointer;
  }
  .pair-btn:disabled { opacity: 0.6; cursor: default; }
  .set-name { font-size: 17px; font-weight: 600; overflow-wrap: anywhere; }
  .set-fields { display: flex; flex-direction: column; }
  .field { display: flex; align-items: center; gap: 12px; min-height: 48px; }
  .field-label { flex: 1; font-size: 15px; }
  .field-input {
    width: 88px; min-height: 40px; box-sizing: border-box; padding: 6px 10px; text-align: center;
    font: inherit; font-size: 16px; color: #F3F5F7; background: #1E2630;
    border: 1px solid #4B5563; border-radius: 10px;
  }
  .toggle { width: 24px; height: 24px; margin: 0 32px; accent-color: #F59E0B; cursor: pointer; }
  .set-links { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }
  .set-links:empty { display: none; }
  .link {
    display: flex; align-items: center; gap: 8px; min-height: 40px; padding: 6px 14px;
    border: 1px solid #4B5563; border-radius: 20px; background: #1E2630; color: #F3F5F7;
    font: inherit; font-size: 14px; cursor: pointer;
  }
  .link:hover { background: #313B48; }

  .hint { margin: 0; font-size: 13px; color: #CBD2D9; text-align: center; line-height: 1.45; }
  .stop {
    position: relative; z-index: 3;   /* above the sheet: STOP always works */
    min-height: 56px; border: none; border-radius: 14px; background: #DC2626;
    color: #FFFFFF; font-size: 17px; font-weight: 700; cursor: pointer; letter-spacing: 0.04em;
  }
  .err { margin: -6px 0 0; min-height: 0; font-size: 13px; color: #FCA5A5; text-align: center; }
  .err:empty { display: none; }
  .foot {
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px;
    font-size: 13px; color: #CBD2D9; border-top: 1px solid #2E3845; padding-top: 12px;
  }
  .last { flex: 1; min-width: 0; }
  @media (prefers-reduced-motion: reduce) { .big, .picker-chev { transition: none; } }
`;

customElements.define("dog-collar-remote-card", DogCollarRemoteCard);
// The card's name before 3.0, so dashboards that still use it keep working.
if (!customElements.get("jugbow-remote-card")) {
  customElements.define("jugbow-remote-card", class extends DogCollarRemoteCard {});
}

// Show it in the dashboard's "Add card" picker.
window.customCards = window.customCards || [];
window.customCards.push({
  type: "dog-collar-remote-card",
  name: "Dog Collar Remote",
  description: "Remote-style control for dog training collars: pick a collar (and transmitter), set levels, press or hold.",
});

console.info(`%c DOG-COLLAR-REMOTE-CARD %c v${CARD_VERSION} `, "background:#14B8A6;color:#04201D", "");
