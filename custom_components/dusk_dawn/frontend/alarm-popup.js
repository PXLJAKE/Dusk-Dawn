/* Dusk & Dawn: alarm popup.
 *
 * Home Assistant loads this module on every page of its frontend (also inside
 * the companion app). While a spot's alarm rings it shows a dialog on top of
 * whatever is open, with "Snooze" and "Stop". The data comes from the
 * websocket subscription dusk_dawn/alarm_popup; the switch for it is in the
 * panel under Automatik ("Popup in Home Assistant").
 */
(() => {
  if (window.__duskDawnAlarmPopup) return;
  window.__duskDawnAlarmPopup = true;

  const TEXT = {
    de: { title: "Wecker klingelt", body: "Guten Morgen! Zeit aufzustehen.", snooze: "Schlummern ({m} min)", stop: "Wecker aus", hide: "Ausblenden" },
    en: { title: "Alarm ringing", body: "Good morning! Time to get up.", snooze: "Snooze ({m} min)", stop: "Stop alarm", hide: "Hide" },
  };
  const CSS = `
    :host { all: initial; }
    .back { position: fixed; inset: 0; z-index: 2147483000; display: grid; place-items: center; padding: 16px;
      background: rgba(8, 10, 20, .62); -webkit-backdrop-filter: blur(6px); backdrop-filter: blur(6px);
      font: 16px/1.4 var(--ha-font-family-body, var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif)); }
    .box { box-sizing: border-box; width: min(420px, 100%); max-height: 100%; overflow: auto; padding: 28px 22px 20px;
      border-radius: 24px; text-align: center; color: var(--primary-text-color, #1c1c1e);
      background: var(--ha-card-background, var(--card-background-color, #fff)); box-shadow: 0 18px 60px rgba(0, 0, 0, .45); }
    .sun { width: 56px; height: 56px; margin: 0 auto 6px; color: #f5a524; animation: pulse 1.6s ease-in-out infinite; }
    @keyframes pulse { 50% { transform: scale(1.12); } }
    @media (prefers-reduced-motion: reduce) { .sun { animation: none; } }
    .time { font-size: 56px; font-weight: 700; line-height: 1.05; font-variant-numeric: tabular-nums; letter-spacing: -1px; }
    h2 { margin: 6px 0 2px; font-size: 20px; font-weight: 600; }
    p { margin: 0 0 18px; color: var(--secondary-text-color, #6b6b70); }
    .spot + .spot { margin-top: 18px; padding-top: 18px; border-top: 1px solid var(--divider-color, rgba(128, 128, 128, .3)); }
    .name { font-weight: 600; margin-bottom: 10px; }
    .btns { display: grid; gap: 10px; }
    button { all: unset; box-sizing: border-box; display: block; width: 100%; min-height: 54px; padding: 14px 16px; border-radius: 16px;
      text-align: center; font: inherit; font-weight: 600; cursor: pointer; -webkit-tap-highlight-color: transparent; }
    button:focus-visible { outline: 3px solid var(--primary-color, #03a9f4); outline-offset: 2px; }
    button[disabled] { opacity: .5; pointer-events: none; }
    .stop { background: #f5a524; color: #1b1300; }
    .snooze { background: var(--secondary-background-color, rgba(128, 128, 128, .16)); color: inherit; }
    .hide { min-height: 0; margin-top: 12px; padding: 8px; font-weight: 400; font-size: 14px; color: var(--secondary-text-color, #6b6b70); }
  `;
  const SUN = `<svg class="sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 18h18M6.3 18a5.7 5.7 0 0 1 11.4 0M12 5.5v3M4.6 9.6l2.1 2.1M19.4 9.6l-2.1 2.1"/></svg>`;
  const esc = (v) => String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let host = null;
  let ringing = [];
  let hidden = new Set(); // spots whose popup was closed without stopping the alarm
  let clock = null;
  let connection = null;

  const hass = () => document.querySelector("home-assistant")?.hass;
  const text = () => TEXT[String(hass()?.language || navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en"];
  const now = () => new Date().toLocaleTimeString(hass()?.language || undefined, { hour: "2-digit", minute: "2-digit" });

  function close() {
    if (clock) clearInterval(clock);
    clock = null;
    host?.remove();
    host = null;
  }

  function render() {
    const shown = ringing.filter((r) => !hidden.has(r.entry_id));
    if (!shown.length) return close();
    const t = text();
    if (!host) {
      host = document.createElement("dusk-dawn-alarm-popup");
      host.attachShadow({ mode: "open" });
      document.body.appendChild(host);
      host.shadowRoot.addEventListener("click", onClick);
      clock = setInterval(() => {
        const el = host?.shadowRoot.querySelector(".time");
        if (el) el.textContent = now();
      }, 5000);
    }
    const several = shown.length > 1 || ringing.length > 1;
    host.shadowRoot.innerHTML = `<style>${CSS}</style>
      <div class="back"><div class="box" role="alertdialog" aria-modal="true" aria-labelledby="t" aria-describedby="b">
        ${SUN}<div class="time">${esc(now())}</div><h2 id="t">${esc(t.title)}</h2><p id="b">${esc(t.body)}</p>
        ${shown.map((r) => `<div class="spot">${several ? `<div class="name">${esc(r.name)}</div>` : ""}<div class="btns">
          <button class="stop" data-do="stop_alarm" data-id="${esc(r.entry_id)}">${esc(t.stop)}</button>
          <button class="snooze" data-do="snooze" data-id="${esc(r.entry_id)}">${esc(t.snooze.replace("{m}", r.snooze_min))}</button>
        </div></div>`).join("")}
        <button class="hide" data-do="hide">${esc(t.hide)}</button>
      </div></div>`;
    host.shadowRoot.querySelector(".stop")?.focus({ preventScroll: true });
  }

  function onClick(ev) {
    const btn = ev.target.closest?.("button[data-do]");
    if (!btn) return;
    const action = btn.dataset.do;
    if (action === "hide") {
      ringing.forEach((r) => hidden.add(r.entry_id));
      return render();
    }
    btn.disabled = true;
    connection
      ?.sendMessagePromise({ type: "dusk_dawn/command", entry_id: btn.dataset.id, action })
      .catch((err) => { btn.disabled = false; console.warn("Dusk & Dawn: alarm popup", err); });
  }

  function update(event) {
    ringing = Array.isArray(event?.ringing) ? event.ringing : [];
    const ids = new Set(ringing.map((r) => r.entry_id));
    hidden = new Set([...hidden].filter((id) => ids.has(id))); // the next alarm shows again
    render();
  }

  async function start() {
    for (let i = 0; i < 600 && !hass()?.connection; i++) await new Promise((r) => setTimeout(r, 500));
    connection = hass()?.connection;
    if (!connection) return;
    try {
      // subscribeMessage subscribes again by itself after a reconnect (phone woke up, HA restarted)
      await connection.subscribeMessage(update, { type: "dusk_dawn/alarm_popup" });
    } catch (err) {
      console.warn("Dusk & Dawn: alarm popup not available", err);
    }
  }
  start();
})();
