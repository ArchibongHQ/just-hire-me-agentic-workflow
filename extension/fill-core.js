"use strict";
/* Pure field matching for the fill-only extension. No DOM writes here,
   no network, and nothing that can submit a form. The content script
   asks this module which profile value belongs in which field, then
   fills and highlights. The user reviews and submits by hand. */

var PROFILE_FIELDS = [
  "firstName", "lastName", "fullName", "email", "phone",
  "linkedin", "website", "city", "country"
];

/* Ordered rules: first match wins, so specific patterns come first. */
var RULES = [
  ["linkedin", /linkedin/],
  ["firstName", /first.?name|given.?name|forename/],
  ["lastName", /last.?name|family.?name|surname/],
  ["fullName", /full.?name|your.?name|^name$|candidate.?name|legal.?name/],
  ["email", /e.?mail/],
  ["phone", /phone|mobile|telephone|contact.?number/],
  ["website", /website|portfolio|personal.?site|github|url/],
  ["city", /city|town/],
  ["country", /country/]
];

function fieldKeyFor(descriptor) {
  var text = String(descriptor || "").toLowerCase();
  if (!text) return null;
  if (/password|salary|compensation|cover|resume|cv|upload|date|birth|gender|race|ethnic|veteran|disab|authori[sz]|sponsor|visa|consent|agree/.test(text)) {
    return null; /* never touch secrets, documents or declarations */
  }
  for (var i = 0; i < RULES.length; i++) {
    if (RULES[i][1].test(text)) return RULES[i][0];
  }
  return null;
}

function valueFor(profile, key) {
  if (!profile || !key) return "";
  if (key === "fullName" && !profile.fullName) {
    return [profile.firstName, profile.lastName].filter(Boolean).join(" ");
  }
  return profile[key] || "";
}

function planFills(descriptors, profile) {
  /* descriptors: [{id, label, type, value}] -> [{id, key, value}] */
  var plan = [];
  (descriptors || []).forEach(function (d) {
    if (d.value) return; /* never overwrite what the user typed */
    if (d.type && !/^(text|email|tel|url|search|)$/.test(d.type)) return;
    var key = fieldKeyFor(d.label);
    var value = valueFor(profile, key);
    if (key && value) plan.push({ id: d.id, key: key, value: value });
  });
  return plan;
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { PROFILE_FIELDS, fieldKeyFor, valueFor, planFills };
}
