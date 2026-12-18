"use strict";
const test = require("node:test");
const assert = require("node:assert");
const { fieldKeyFor, planFills } = require("../fill-core.js");

const profile = { firstName: "Ada", lastName: "Example",
  email: "ada@example.com", phone: "+234 800 000 0000",
  linkedin: "https://www.linkedin.com/in/example", city: "Lagos",
  country: "Nigeria", website: "https://example.com" };

test("matches the common application fields", () => {
  assert.equal(fieldKeyFor("First Name *"), "firstName");
  assert.equal(fieldKeyFor("Last name"), "lastName");
  assert.equal(fieldKeyFor("Email address"), "email");
  assert.equal(fieldKeyFor("Mobile phone"), "phone");
  assert.equal(fieldKeyFor("LinkedIn Profile URL"), "linkedin");
  assert.equal(fieldKeyFor("City"), "city");
});

test("never touches secrets, documents or declarations", () => {
  for (const label of ["Password", "Expected salary", "Cover letter",
      "Upload CV", "Date of birth", "Are you authorised to work here?",
      "Will you need visa sponsorship?", "I agree to the terms",
      "Gender", "Veteran status"]) {
    assert.equal(fieldKeyFor(label), null, label);
  }
});

test("plan fills empty fields and never overwrites typed values", () => {
  const plan = planFills([
    { id: 0, label: "First name", type: "text", value: "" },
    { id: 1, label: "Email", type: "email", value: "typed@example.com" },
    { id: 2, label: "Full name", type: "text", value: "" },
    { id: 3, label: "Submit", type: "submit", value: "" },
    { id: 4, label: "Password", type: "password", value: "" }
  ], profile);
  assert.deepEqual(plan, [
    { id: 0, key: "firstName", value: "Ada" },
    { id: 2, key: "fullName", value: "Ada Example" }
  ]);
});
