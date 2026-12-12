// Placeholder: a later task replaces this file. Props: {panel: 'gear'|'xfer', nav, onClose, update} (see app.js)
import { html } from "/web/vendor/preact-htm.js";
import { Modal } from "../ui/modal.js";

export default function GearView(props) {
  return html`<${Modal} title="Coming soon" onClose=${props.onClose}>
    <p>This part of Animus 2.0 is still being built.</p>
    <button type="button" onClick=${props.onClose}>Close</button>
  <//>`;
}
