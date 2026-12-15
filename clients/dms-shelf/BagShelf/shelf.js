.pragma library

// Pure helpers of the Bag Shelf plugin (ADR-0048): what to hand to bagc, and how to read its
// answers. No QML types here, so the logic can be tested with Node (clients/dms-shelf/test).

var URL_RE = /^https?:\/\/\S+$/i;

function isUrl(text) {
    return URL_RE.test(String(text || "").trim());
}

// A local path from a dropped file URL ("file:///home/a/Rechnung%20M%C3%A4rz.pdf"), else "".
function localPath(uri) {
    var text = String(uri || "");
    var match = /^file:\/\/(localhost)?(\/[^?#]*)$/.exec(text);
    if (!match)
        return "";
    try {
        return decodeURIComponent(match[2]);
    } catch (e) {
        return "";
    }
}

// Arguments for `bagc add` from a drop: files and links from its URLs, else its text (a single
// http(s) address becomes a link). null when nothing usable was dropped.
function dropArgs(urls, text) {
    var args = [];
    var list = urls || [];
    for (var i = 0; i < list.length; i++) {
        var uri = String(list[i]);
        var path = localPath(uri);
        if (path)
            args.push(path);
        else if (isUrl(uri))
            args.push(uri.trim());
    }
    if (args.length > 0)
        return args;
    return textArgs(text);
}

// Arguments for typed or dropped text: a link stays a link, anything else is text.
function textArgs(text) {
    var value = String(text || "");
    if (!value.trim())
        return null;
    if (isUrl(value))
        return [value.trim()];
    // One argument, so text that starts with "-" is never read as an option.
    return ["--text=" + value];
}

function parse(stdout) {
    try {
        return JSON.parse(stdout);
    } catch (e) {
        return null;
    }
}

function firstLine(text) {
    var line = String(text || "").trim().split("\n")[0] || "";
    return line.length > 160 ? line.slice(0, 159) + "…" : line;
}

// The status line after `bagc add --json`: {text, error}.
function saveResult(stdout, exitCode) {
    var rows = parse(stdout);
    if (!Array.isArray(rows))
        return { text: "Nicht gespeichert: " + (firstLine(stdout) || "bagc antwortet nicht"), error: true };
    var saved = rows.filter(function (row) { return row && row.id; });
    var failed = rows.filter(function (row) { return row && row.error; });
    if (failed.length > 0) {
        var first = failed[0];
        var reason = first.input + ": " + first.error;
        var prefix = saved.length > 0 ? saved.length + " gespeichert, " : "";
        return { text: prefix + failed.length + " nicht gespeichert (" + reason + ")", error: true };
    }
    if (exitCode !== 0)
        return { text: "Nicht gespeichert: " + firstLine(stdout), error: true };
    var duplicate = saved.some(function (row) { return row.duplicate_of; });
    var text = saved.length === 1 ? "In der Tasche." : saved.length + " Einträge in der Tasche.";
    return { text: duplicate ? text + " (Inhalt war schon da)" : text, error: false };
}

// Items from `bagc recent --json`: {items, error}.
function parseRecent(stdout, exitCode) {
    var rows = parse(stdout);
    if (exitCode !== 0 || !Array.isArray(rows))
        return { items: [], error: "Zuletzt Eingestecktes nicht geladen: " + (firstLine(stdout) || "bagc antwortet nicht") };
    return { items: rows.map(entry), error: "" };
}

var ICONS = { text: "notes", url: "link", image: "image", document: "picture_as_pdf", file: "description" };

function entry(row) {
    var title = row.title || row.original_filename || row.source_url || row.excerpt || row.user_note || row.kind;
    var line = String(title || "").replace(/\s+/g, " ").trim();
    return {
        id: String(row.id),
        kind: String(row.kind),
        label: line.length > 80 ? line.slice(0, 79) + "…" : line,
        icon: ICONS[row.kind] || "inventory_2",
        // Files are downloaded; text and links can go to the clipboard.
        copyable: row.kind === "text" || row.kind === "url"
    };
}
