/*
 * jugbow-remote-card.js — the "Trainer remote" dashboard card for Jugbow Dog Collar Remote
 * ------------------------------------------------------------------------------
 * Served by the jugbow integration itself (see __init__.py), so after
 * installing the integration you only add this to a dashboard:
 *
 *     type: custom:jugbow-remote-card
 *     # optional:
 *     title: Trainer remote      # header text
 *     collar: Rex                # collar selected when the card first loads
 *
 * What it shows (layout "E" from the design canvas):
 *   - a dropdown of every collar: its NAME, with "REMOTEID · channel N" under it
 *   - Beep / Vibrate / Shock side by side, each with its OWN dial and − / +
 *     (beep 1–8, vibrate 1–16, shock 1–that collar's Max shock level)
 *   - a big round button per command that works like the real remote:
 *       press  = sent once
 *       hold   = keeps repeating until you let go (up to the collar's
 *                "Longest hold" limit, enforced by the integration/firmware)
 *   - a STOP button, and the last command sent
 *
 * Where the data comes from: every collar has a "Last command" sensor whose
 * attributes carry everything needed (jugbow_collar: true, name, remote ID,
 * channel, limits, levels, the level dials' entity IDs and the device ID).
 * The card finds collars by that marker, so it needs no configuration.
 *
 * Talking back: dials -> number.set_value on the collar's level entity;
 * buttons -> jugbow.press (hold: true) on pointer DOWN and jugbow.release on
 * pointer UP; STOP -> jugbow.stop. All safety limits are checked server-side.
 *
 * No build step and no external libraries: plain Web Components.
 */

const CARD_VERSION = "2.1.1";

// The three commands, in display order, with their look.
const MODES = [
  { key: "beep",    label: "Beep",    color: "#14B8A6", ink: "#5EEAD4", btnInk: "#04201D" },
  { key: "vibrate", label: "Vibrate", color: "#A78BFA", ink: "#C4B5FD", btnInk: "#1E1040" },
  { key: "shock",   label: "Shock",   color: "#F59E0B", ink: "#FCD34D", btnInk: "#FCD34D" },
];

// Inline stroke icons (24x24) for the big buttons.
const ICONS = {
  beep:
    '<path d="M11 5 6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a10 10 0 0 1 0 14"/>',
  vibrate:
    '<rect x="8" y="4" width="8" height="16" rx="2"/><path d="M4 8v8M20 8v8"/>',
  shock: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  lock:
    '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
};

// localStorage key for "which collar was selected last" (per browser).
const LS_KEY = "jugbow-remote-card:selected";

class JugbowRemoteCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._selected = null;      // device_id of the selected collar
    this._signature = "";       // collar list fingerprint: rebuild DOM when it changes
    this._held = null;          // {deviceId, mode} while a big button is held down
    this._pendingLevel = {};    // mode -> level we just set, until HA confirms it
    this._errorTimer = null;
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
      .filter((s) => s.attributes && s.attributes.jugbow_collar === true && s.attributes.device_id)
      .map((s) => ({ ...s.attributes, last_sent: s.state, entity_id: s.entity_id }))
      .sort((a, b) => String(a.collar_name).localeCompare(String(b.collar_name)));
  }

  /** The collar to show: the chosen one, else the configured one, else the first. */
  _current(collars) {
    let pick = collars.find((c) => c.device_id === this._selected);
    if (!pick) {
      let saved = null;
      try {
        saved = window.localStorage.getItem(LS_KEY);
      } catch (e) {
        /* storage blocked: fine, just don't remember */
      }
      pick =
        collars.find((c) => c.device_id === saved) ||
        collars.find((c) => this._config.collar && c.collar_name === this._config.collar) ||
        collars[0];
      if (pick) this._selected = pick.device_id;
    }
    return pick;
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
    const sig = JSON.stringify([
      this._config.title,
      this._selected,
      collars.map((c) => [c.device_id, c.collar_name, c.remote_id, c.channel, c.shock_enabled]),
    ]);
    if (sig !== this._signature) {
      this._signature = sig;
      this._build(collars, cur);
    }
    if (cur) this._update(cur);
  }

  _build(collars, cur) {
    const root = this.shadowRoot;
    root.innerHTML = `<style>${STYLE}</style>`;
    const card = document.createElement("ha-card");
    root.appendChild(card);

    const wrap = el("div", "remote");
    card.appendChild(wrap);

    // Header
    const head = el("div", "head");
    head.appendChild(el("h2", "title", this._config.title));
    wrap.appendChild(head);

    if (!cur) {
      wrap.appendChild(
        el(
          "p",
          "empty",
          "No collars yet. Add one on Settings → Devices & services → Jugbow Dog Collar Remote, " +
            "or press its remote near the transmitter."
        )
      );
      return;
    }

    // Collar dropdown: a native <select> (keyboard + screen reader friendly),
    // styled as a two-line box; the second line sits under the name.
    const pickBox = el("label", "picker");
    const names = el("span", "picker-text");
    const sel = document.createElement("select");
    sel.setAttribute("aria-label", "Collar");
    collars.forEach((c) => {
      const o = document.createElement("option");
      o.value = c.device_id;
      o.textContent = c.collar_name;
      if (c.device_id === cur.device_id) o.selected = true;
      sel.appendChild(o);
    });
    sel.addEventListener("change", () => {
      this._selected = sel.value;
      this._pendingLevel = {};
      try {
        window.localStorage.setItem(LS_KEY, sel.value);
      } catch (e) {
        /* ignore */
      }
      this._render();
    });
    names.appendChild(el("span", "picker-name", cur.collar_name));
    names.appendChild(el("span", "picker-sub", `${cur.remote_id} · channel ${cur.channel}`));
    pickBox.appendChild(names);
    pickBox.appendChild(svg(ICONS.chevron, 20, "picker-chev"));
    pickBox.appendChild(sel); // invisible, on top: the whole box opens it
    wrap.appendChild(pickBox);

    // Three command columns
    const grid = el("div", "grid");
    wrap.appendChild(grid);
    this._cols = {};
    MODES.forEach((m) => {
      const col = el("div", "col");
      col.style.setProperty("--c", m.color);
      col.style.setProperty("--ink", m.ink);
      col.style.setProperty("--btn-ink", m.btnInk);

      col.appendChild(el("div", "col-label", m.label));

      const dial = el("div", "dial");
      const face = el("div", "dial-face");
      const num = el("div", "dial-num", "–");
      const of = el("div", "dial-of", "");
      face.appendChild(num);
      face.appendChild(of);
      dial.appendChild(face);
      col.appendChild(dial);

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
      this._cols[m.key] = { dial, num, of, minus, plus, big };
    });

    wrap.appendChild(
      el("p", "hint", "Press = send once · Hold = keeps repeating until you let go")
    );

    const stop = el("button", "stop", "STOP");
    stop.addEventListener("click", () => this._call("stop", {}));
    wrap.appendChild(stop);

    this._err = el("p", "err", "");
    this._err.setAttribute("role", "status");
    wrap.appendChild(this._err);

    const foot = el("div", "foot");
    this._lastEl = el("span", "last", "");
    this._limitEl = el("span", "limit", "");
    foot.appendChild(this._lastEl);
    foot.appendChild(this._limitEl);
    wrap.appendChild(foot);
  }

  /** Refresh numbers, rings and footer without touching the DOM structure. */
  _update(cur) {
    if (!this._cols) return;
    MODES.forEach((m) => {
      const c = this._cols[m.key];
      const max = (cur.level_max && cur.level_max[m.key]) || 1;
      let level = (cur.levels && cur.levels[m.key]) || 1;
      // Show what we just set until HA reports it, so taps feel instant.
      const pend = this._pendingLevel[m.key];
      if (pend !== undefined) {
        if (pend === level) delete this._pendingLevel[m.key];
        else level = pend;
      }
      level = Math.max(1, Math.min(level, max));
      c.num.textContent = String(level);
      c.of.textContent = `of ${max}`;
      const deg = Math.round((level / max) * 360);
      c.dial.style.background = `conic-gradient(var(--c) 0deg ${deg}deg, #374151 ${deg}deg 360deg)`;
      c.dial.setAttribute("aria-label", `${m.label} level ${level} of ${max}`);
      c.minus.disabled = level <= 1;
      c.plus.disabled = level >= max;
    });

    const when = cur.last_sent_at ? new Date(cur.last_sent_at) : null;
    const sent = cur.last_sent && !["unknown", "unavailable"].includes(cur.last_sent);
    this._lastEl.textContent = sent
      ? `Last sent: ${cur.last_sent} → ${cur.collar_name}${when ? " · " + when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : ""}`
      : "Nothing sent yet";
    this._limitEl.textContent = cur.shock_enabled ? `Shock max ${cur.max_shock}` : "Shock locked";
  }

  // ---- Actions ----------------------------------------------------------------
  /** − / + on a dial: set the collar's level entity. */
  _nudge(mode, delta) {
    const cur = this._current(this._collars());
    if (!cur) return;
    const ent = cur.level_entities && cur.level_entities[mode];
    if (!ent) return;
    const max = cur.level_max[mode];
    const now = this._pendingLevel[mode] ?? cur.levels[mode] ?? 1;
    const next = Math.max(1, Math.min(now + delta, max));
    if (next === now) return;
    this._pendingLevel[mode] = next;
    this._update(cur);
    this._hass
      .callService("number", "set_value", { entity_id: ent, value: next })
      .catch((e) => this._showError(e));
  }

  /**
   * Press-and-hold like the real remote:
   *   pointer DOWN  -> jugbow.press(hold: true)  (sends now, then repeats)
   *   pointer UP / leaves / cancelled -> jugbow.release
   * A quick tap is DOWN+UP before the first repeat = exactly one packet.
   * Keyboard: Space/Enter down/up does the same.
   */
  _wireHold(btn, mode) {
    const down = (ev) => {
      if (this._held) return;
      if (ev.pointerId !== undefined) {
        try {
          btn.setPointerCapture(ev.pointerId);
        } catch (e) {
          /* ignore */
        }
      }
      ev.preventDefault();
      btn.classList.add("pressed");
      const cur = this._current(this._collars());
      if (!cur) return;
      this._held = { deviceId: cur.device_id, mode };
      this._call("press", { mode, hold: true });
    };
    const up = () => {
      btn.classList.remove("pressed");
      if (!this._held) return;
      const held = this._held;
      this._held = null;
      this._hass
        .callService("jugbow", "release", { collar: held.deviceId })
        .catch((e) => this._showError(e));
    };
    btn.addEventListener("pointerdown", down);
    btn.addEventListener("pointerup", up);
    btn.addEventListener("pointercancel", up);
    btn.addEventListener("lostpointercapture", up);
    btn.addEventListener("contextmenu", (e) => e.preventDefault()); // no long-press menu
    btn.addEventListener("keydown", (e) => {
      if ((e.key === " " || e.key === "Enter") && !e.repeat) down(e);
    });
    btn.addEventListener("keyup", (e) => {
      if (e.key === " " || e.key === "Enter") up();
    });
  }

  /** Call jugbow.<service> for the selected collar. */
  _call(service, data) {
    const cur = this._current(this._collars());
    if (!cur) return;
    this._hass
      .callService("jugbow", service, { collar: cur.device_id, ...data })
      .catch((e) => this._showError(e));
  }

  _showError(e) {
    if (!this._err) return;
    this._err.textContent = (e && e.message) || String(e);
    clearTimeout(this._errorTimer);
    this._errorTimer = setTimeout(() => {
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

  .picker {
    position: relative; display: flex; align-items: center; gap: 12px;
    min-height: 64px; padding: 10px 16px; box-sizing: border-box;
    border: 1px solid #3B4654; border-radius: 16px; background: #2B3440; cursor: pointer;
  }
  .picker:focus-within { outline: 2px solid #93C5FD; outline-offset: 2px; }
  .picker-text { flex: 1; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .picker-name { font-size: 17px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .picker-sub { font-size: 13px; color: #CBD2D9; }
  .picker-chev { color: #CBD2D9; display: flex; }
  .picker select {
    position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0;
    cursor: pointer; font-size: 16px;
  }

  .grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  .col { display: flex; flex-direction: column; align-items: center; gap: 10px; }
  .col-label { font-size: 13px; font-weight: 600; color: var(--ink); }
  .dial {
    width: 104px; max-width: 100%; aspect-ratio: 1; border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    background: #374151;
  }
  .dial-face {
    width: 85%; aspect-ratio: 1; border-radius: 50%; background: #1E2630;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
  }
  .dial-num { font-size: 32px; font-weight: 700; line-height: 1; }
  .dial-of { font-size: 11px; color: #CBD2D9; }
  .steps { display: flex; gap: 8px; }
  .step {
    width: 44px; height: 44px; border-radius: 50%; border: 1px solid #4B5563;
    background: #2B3440; color: #F3F5F7; font-size: 20px; cursor: pointer;
  }
  .step:disabled { opacity: 0.35; cursor: default; }
  .big {
    width: 88px; height: 88px; max-width: 100%; border-radius: 50%; border: none;
    background: var(--c); color: var(--btn-ink); cursor: pointer;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    touch-action: none; user-select: none; -webkit-user-select: none;
    -webkit-touch-callout: none; transition: transform 80ms ease, filter 80ms ease;
  }
  .col:last-child .big:not(.locked) { background: #3A2A12; border: 3px solid var(--c); }
  .big.pressed { transform: scale(0.92); filter: brightness(1.2); }
  .big.locked {
    background: transparent; border: 2px dashed #4B5563; color: #9AA4AF; cursor: not-allowed;
  }
  .big-sub { font-size: 11px; }
  .icon { display: flex; }
  button:focus-visible { outline: 2px solid #93C5FD; outline-offset: 2px; }

  .hint { margin: 0; font-size: 13px; color: #CBD2D9; text-align: center; line-height: 1.45; }
  .stop {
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
  @media (prefers-reduced-motion: reduce) { .big { transition: none; } }
`;

customElements.define("jugbow-remote-card", JugbowRemoteCard);

// Show it in the dashboard's "Add card" picker.
window.customCards = window.customCards || [];
window.customCards.push({
  type: "jugbow-remote-card",
  name: "Jugbow trainer remote",
  description: "Remote-style control for Jugbow collars: pick a collar, set levels, press or hold.",
});

console.info(`%c JUGBOW-REMOTE-CARD %c v${CARD_VERSION} `, "background:#14B8A6;color:#04201D", "");
