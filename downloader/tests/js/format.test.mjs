import { test } from "node:test";
import assert from "node:assert/strict";
import { formatBytes, formatDuration, formatEta } from "../../static/downloader/js/format.js";
import { measure, fit } from "../../static/downloader/js/filename.js";

test("tailles et durées", () => {
  assert.deepEqual([0, NaN, 1023, 1536].map(formatBytes), ["0 o", "0 o", "1023 o", "1,5 Ko"]);
  assert.deepEqual([65, 3661, -1].map(formatDuration), ["1:05", "1:01:01", ""]);
  assert.deepEqual([42, 125, 3700].map(formatEta), ["42 s", "2 min 05 s", "1 h 01 min"]);
});

test("un nom est raccourci sans couper un caractère", () => {
  assert.equal(measure("é😀"), 6);
  assert.equal(measure("é😀", "utf16"), 3);
  assert.equal(fit("ab 😀", 5), "ab");
  assert.equal(fit("court", 50), "court");
});
