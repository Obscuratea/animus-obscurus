// Themed replacement for window.prompt.
//   const v = await ask({ title: "Your name", label: "Shown to friends", value: me, hint: "Up to 40 characters" });
//   v is the text (trimmed only by the caller), or null when cancelled.
import { html, useState } from "/web/vendor/preact-htm.js";
import { Modal, openModal } from "./modal.js";

function AskBox({ title, label, value, hint, okText, placeholder, multiline, close }) {
  const [v, setV] = useState(value ?? "");
  const submit = ev => { ev.preventDefault(); close(v); };
  return html`<${Modal} title=${title} onClose=${() => close(null)} class="ask">
    <form onSubmit=${submit}>
      ${label && html`<label class="asklabel" for="askInput">${label}</label>`}
      ${multiline
        ? html`<textarea id="askInput" class="askinput" rows="4" value=${v} placeholder=${placeholder} onInput=${e => setV(e.currentTarget.value)} />`
        : html`<input id="askInput" class="askinput" value=${v} placeholder=${placeholder} autocomplete="off" onInput=${e => setV(e.currentTarget.value)} />`}
      ${hint && html`<p class="askhint">${hint}</p>`}
      <div class="askbtns">
        <button type="button" onClick=${() => close(null)}>Cancel</button>
        <button type="submit" class="addbtn">${okText || "OK"}</button>
      </div>
    </form>
  <//>`;
}

export function ask({ title, label = "", value = "", hint = "", okText = "", placeholder = "", multiline = false } = {}) {
  return openModal(close => html`<${AskBox} title=${title} label=${label} value=${value} hint=${hint} okText=${okText}
    placeholder=${placeholder} multiline=${multiline} close=${close} />`);
}
