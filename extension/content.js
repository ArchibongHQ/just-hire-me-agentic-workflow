"use strict";
/* Fill-only content script. It fills empty profile fields, highlights
   what it filled, and stops. It contains no submit, click-through or
   navigation logic: the user reviews the form and sends it by hand. */

function descriptorFor(el, index) {
  var label = "";
  if (el.id) {
    var lab = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
    if (lab) label = lab.textContent;
  }
  if (!label && el.closest("label")) label = el.closest("label").textContent;
  var text = [label, el.getAttribute("aria-label"), el.placeholder,
              el.name, el.id, el.autocomplete].filter(Boolean).join(" ");
  return { id: index, label: text, type: (el.type || "").toLowerCase(),
           value: el.value || "" };
}

function setValue(el, value) {
  var proto = el.tagName === "TEXTAREA"
    ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  var setter = Object.getOwnPropertyDescriptor(proto, "value").set;
  setter.call(el, value);
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  el.style.outline = "2px solid #1d6f42";
  el.title = "Filled by Just Hire Me. Check it before you submit.";
}

chrome.runtime.onMessage.addListener(function (msg, sender, reply) {
  if (!msg || msg.type !== "jhm-fill") return;
  chrome.storage.local.get("jhmProfile", function (data) {
    var profile = data.jhmProfile || {};
    var fields = Array.prototype.slice.call(
      document.querySelectorAll("input, textarea"));
    var plan = planFills(fields.map(descriptorFor), profile);
    plan.forEach(function (item) { setValue(fields[item.id], item.value); });
    reply({ filled: plan.length,
            keys: plan.map(function (p) { return p.key; }) });
  });
  return true; /* async reply */
});
