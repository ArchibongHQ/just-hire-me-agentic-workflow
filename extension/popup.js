"use strict";
var LABELS = { firstName: "First name", lastName: "Last name",
  fullName: "Full name", email: "Email", phone: "Phone",
  linkedin: "LinkedIn URL", website: "Website or portfolio",
  city: "City", country: "Country" };
var box = document.getElementById("fields");
PROFILE_FIELDS.forEach(function (key) {
  var label = document.createElement("label");
  label.textContent = LABELS[key];
  label.htmlFor = "f-" + key;
  var input = document.createElement("input");
  input.id = "f-" + key;
  input.dataset.key = key;
  input.addEventListener("input", save);
  box.appendChild(label);
  box.appendChild(input);
});
function save() {
  var profile = {};
  box.querySelectorAll("input").forEach(function (i) {
    profile[i.dataset.key] = i.value.trim();
  });
  chrome.storage.local.set({ jhmProfile: profile });
}
chrome.storage.local.get("jhmProfile", function (data) {
  var profile = data.jhmProfile || {};
  box.querySelectorAll("input").forEach(function (i) {
    i.value = profile[i.dataset.key] || "";
  });
});
document.getElementById("fill").addEventListener("click", function () {
  var status = document.getElementById("status");
  chrome.tabs.query({ active: true, currentWindow: true }, function (tabs) {
    if (!tabs[0]) { status.textContent = "No active tab."; return; }
    chrome.tabs.sendMessage(tabs[0].id, { type: "jhm-fill" }, function (res) {
      if (chrome.runtime.lastError || !res) {
        status.textContent = "Nothing filled. This page is not LinkedIn, Indeed or Workday, or it needs a reload.";
        return;
      }
      status.textContent = res.filled
        ? "Filled " + res.filled + " field(s): " + res.keys.join(", ") +
          ". Check each one, then submit yourself."
        : "No empty matching fields found. Nothing was changed.";
    });
  });
});
