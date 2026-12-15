// Tests for BagShelf/shelf.js, loaded as QML would: a plain script after its pragma line.
import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";

const source = readFileSync(new URL("../BagShelf/shelf.js", import.meta.url), "utf8").replace(/^\.pragma library\n/, "");
const context = {};
vm.runInNewContext(source, context);
// Values from the script's own realm, as plain data for deepEqual.
const plain = (value) => (value === undefined ? value : JSON.parse(JSON.stringify(value)));
const Shelf = Object.fromEntries(
  Object.entries(context).map(([name, value]) => [name, typeof value === "function" ? (...args) => plain(value(...args)) : value]),
);

test("dropped files and links become bagc add arguments", () => {
  const urls = ["file:///home/a/Rechnung%20M%C3%A4rz.pdf", "https://example.org/a?b=1", "smb://host/x", "file://localhost/tmp/b.png"];
  assert.deepEqual(Shelf.dropArgs(urls, "ignored"), ["/home/a/Rechnung März.pdf", "https://example.org/a?b=1", "/tmp/b.png"]);
  assert.deepEqual(Shelf.dropArgs([], " https://example.org "), ["https://example.org"]);
  assert.deepEqual(Shelf.dropArgs([], "-rf Idee"), ["--text=-rf Idee"]);
  assert.equal(Shelf.dropArgs([], "   "), null);
  assert.equal(Shelf.dropArgs(["file:///bad%zz"], ""), null);
  assert.equal(Shelf.localPath("file://otherhost/x"), "");
});

test("save results are honest about failures", () => {
  const ok = JSON.stringify([{ input: "a.pdf", id: "1" }]);
  assert.deepEqual(Shelf.saveResult(ok, 0), { text: "In der Tasche.", error: false });
  const dup = JSON.stringify([{ input: "a", id: "1", duplicate_of: "0" }, { input: "b", id: "2" }]);
  assert.deepEqual(Shelf.saveResult(dup, 0), { text: "2 Einträge in der Tasche. (Inhalt war schon da)", error: false });
  const mixed = JSON.stringify([{ input: "a", id: "1" }, { input: "big.iso", error: "Upload too large", status: 413 }]);
  assert.deepEqual(Shelf.saveResult(mixed, 1), { text: "1 gespeichert, 1 nicht gespeichert (big.iso: Upload too large)", error: true });
  assert.deepEqual(Shelf.saveResult("bagc: server not reachable: refused\n", 3), {
    text: "Nicht gespeichert: bagc: server not reachable: refused",
    error: true,
  });
  assert.equal(Shelf.saveResult("", 127).text, "Nicht gespeichert: bagc antwortet nicht");
});

test("recent items get labels, icons and actions", () => {
  const rows = [
    { id: "a", kind: "url", title: null, source_url: "https://example.org" },
    { id: "b", kind: "file", original_filename: "Vertrag.pdf" },
    { id: "c", kind: "text", excerpt: "Zeile 1\n  Zeile 2" },
  ];
  const result = Shelf.parseRecent(JSON.stringify(rows), 0);
  assert.equal(result.error, "");
  assert.deepEqual(
    result.items.map((item) => [item.label, item.icon, item.copyable]),
    [["https://example.org", "link", true], ["Vertrag.pdf", "description", false], ["Zeile 1 Zeile 2", "notes", true]],
  );
  assert.match(Shelf.parseRecent("bagc: No token: run `bagc login`", 2).error, /No token/);
});
