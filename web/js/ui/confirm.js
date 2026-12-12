// Themed replacement for window.confirm.
//   if (await confirmAsk("Remove Frieren from your list?", { okText: "Remove", danger: true })) …
import { html } from "/web/vendor/preact-htm.js";
import { Modal, openModal } from "./modal.js";

export function confirmAsk(text, { title = "", okText = "OK", cancelText = "Cancel", danger = false } = {}) {
  return openModal(close => html`<${Modal} title=${title} onClose=${() => close(false)} class="ask">
    <p class="asktext">${text}</p>
    <div class="askbtns">
      <button type="button" onClick=${() => close(false)}>${cancelText}</button>
      <button type="button" class=${danger ? "danger" : "addbtn"} autofocus onClick=${() => close(true)}>${okText}</button>
    </div>
  <//>`);
}
