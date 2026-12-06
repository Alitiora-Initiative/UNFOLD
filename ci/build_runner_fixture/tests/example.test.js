const test = require("node:test");
const assert = require("node:assert/strict");

test("UNFOLD Node test runtime is available", () => {
  assert.equal(6 * 7, 42);
});
