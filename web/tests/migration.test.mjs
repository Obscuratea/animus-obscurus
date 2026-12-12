import { test } from "node:test";
import assert from "node:assert/strict";
import { migrationView } from "../js/model.js";

const failed = { ok: false, error: "the anime list sheet couldn't be read", from: "/old", at: 5, notes: [] };
const done = { ok: true, error: null, from: "/old", at: 9, notes: ["Far: progress S5 is past the saved seasons; kept in the notes"] };

test("a failed migration locks the page only while the list is empty", () => {
  assert.equal(migrationView({ migration: failed, has_shows: false }).lockout, failed);
  assert.equal(migrationView({ migration: failed, has_shows: true }).lockout, null);
  assert.equal(migrationView({ migration: failed, has_shows: true }).notice, null);
  assert.equal(migrationView(null).lockout, null);
});

test("notes of a good migration show once, until dismissed", () => {
  assert.equal(migrationView({ migration: done, has_shows: true }).notice, done);
  assert.equal(migrationView({ migration: done, has_shows: true }, "9").notice, null);
  assert.equal(migrationView({ migration: done, has_shows: true }, "8").notice, done);
  assert.equal(migrationView({ migration: { ...done, notes: [] }, has_shows: true }).notice, null);
});
