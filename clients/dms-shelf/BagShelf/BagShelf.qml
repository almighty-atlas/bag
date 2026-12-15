import QtQuick
import Quickshell
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins
import "shelf.js" as Shelf

// Bag Shelf (vision C-02, ADR-0048): a DMS bar widget that puts dropped files, links and text,
// typed text or the clipboard into the Bag, and lists what was saved last. It talks to the Bag
// only through bagc (token in the keyring, retries with one Idempotency-Key, no duplicates).
PluginComponent {
    id: root

    property var popoutService: null
    property var recent: []
    property string status: ""
    property bool statusError: false
    property int busyCount: 0
    property int serial: 0
    readonly property bool busy: busyCount > 0
    readonly property string bagc: (pluginData && pluginData.bagcPath) ? pluginData.bagcPath : "bagc"
    readonly property string downloadDir: (pluginData && pluginData.downloadDir) ? pluginData.downloadDir : ""

    // The default pill shows this icon, spins while bagc works and highlights a drag over it.
    pillIcon: "inventory_2"
    pillActive: busy
    pillSpinning: busy
    // The bar pill itself is a drop target: drop a file on it without opening anything.
    pillDropAction: drop => root.takeDrop(drop)

    popoutWidth: 420
    popoutHeight: 560

    // Every bagc call runs as `sh -c '"$0" "$@" 2>&1' bagc ARGS…`: arguments are never parsed by
    // a shell, and error text arrives on stdout for the status line.
    function runBagc(args, done) {
        serial += 1;
        busyCount += 1;
        Proc.runCommand("bagShelf." + serial, ["sh", "-c", "\"$0\" \"$@\" 2>&1", root.bagc].concat(args), (stdout, exitCode) => {
            busyCount -= 1;
            done(stdout || "", exitCode);
        }, 0, 180000);
    }

    function show(text, error) {
        status = text;
        statusError = error;
    }

    function save(args) {
        if (!args) {
            show("Nichts dabei, was die Tasche nehmen kann.", true);
            return;
        }
        show("Wird gespeichert…", false);
        runBagc(["add", "--json"].concat(args), (stdout, exitCode) => {
            const result = Shelf.saveResult(stdout, exitCode);
            show(result.text, result.error);
            refresh();
        });
    }

    function takeDrop(drop) {
        const urls = [];
        if (drop.hasUrls) {
            for (let i = 0; i < drop.urls.length; i++)
                urls.push(String(drop.urls[i]));
        }
        const args = Shelf.dropArgs(urls, drop.hasText ? drop.text : "");
        if (args)
            drop.acceptProposedAction();
        save(args);
    }

    function pasteClipboard() {
        show("Zwischenablage wird gespeichert…", false);
        runBagc(["add", "--json", "--clipboard"], (stdout, exitCode) => {
            const result = Shelf.saveResult(stdout, exitCode);
            show(result.text, result.error);
            refresh();
        });
    }

    function refresh() {
        runBagc(["recent", "--json", "--limit", "8"], (stdout, exitCode) => {
            const result = Shelf.parseRecent(stdout, exitCode);
            if (result.error)
                show(result.error, true);
            else
                recent = result.items;
        });
    }

    function openItem(id) {
        runBagc(["open", id], (stdout, exitCode) => {
            if (exitCode !== 0)
                show("Nicht geöffnet: " + Shelf.firstLine(stdout), true);
        });
    }

    function copyItem(id) {
        serial += 1;
        Proc.runCommand("bagShelf." + serial, ["sh", "-c", "\"$0\" get \"$1\" -o - | dms cl copy", root.bagc, id], (stdout, exitCode) => {
            show(exitCode === 0 ? "In die Zwischenablage kopiert." : "Nicht kopiert.", exitCode !== 0);
        }, 0, 60000);
    }

    function downloadItem(id) {
        serial += 1;
        busyCount += 1;
        const script = "d=\"$1\"; [ -n \"$d\" ] || d=$(xdg-user-dir DOWNLOAD 2>/dev/null); [ -n \"$d\" ] || d=\"$HOME/Downloads\"; "
            + "mkdir -p \"$d\" && cd \"$d\" && \"$0\" get \"$2\" -O 2>&1";
        Proc.runCommand("bagShelf." + serial, ["sh", "-c", script, root.bagc, root.downloadDir, id], (stdout, exitCode) => {
            busyCount -= 1;
            show(exitCode === 0 ? Shelf.firstLine(stdout) : "Nicht heruntergeladen: " + Shelf.firstLine(stdout), exitCode !== 0);
        }, 0, 180000);
    }

    popoutContent: Component {
        PopoutComponent {
            id: popout

            headerText: "Tasche"
            detailsText: root.busy ? "Arbeitet…" : "Ablegen, einfügen oder tippen: alles wird dauerhaft gespeichert."

            Component.onCompleted: root.refresh()

            Column {
                width: parent.width
                spacing: Theme.spacingM

                // Drop zone: files from the file manager, links and text from other apps.
                StyledRect {
                    id: zone

                    property bool over: false

                    width: parent.width
                    height: 96
                    radius: Theme.cornerRadius
                    color: over ? Theme.primaryContainer : Theme.surfaceContainerHigh
                    border.width: 2
                    border.color: over ? Theme.primary : Theme.outlineVariant

                    Column {
                        anchors.centerIn: parent
                        spacing: Theme.spacingXS

                        DIcon {
                            anchors.horizontalCenter: parent.horizontalCenter
                            name: "move_to_inbox"
                            size: Theme.iconSizeLarge
                            color: zone.over ? Theme.primary : Theme.surfaceText
                        }
                        StyledText {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: "Hierher ziehen: Dateien, Links, Text"
                            color: Theme.surfaceText
                            font.pixelSize: Theme.fontSizeMedium
                        }
                    }

                    DropArea {
                        anchors.fill: parent
                        onEntered: zone.over = true
                        onExited: zone.over = false
                        onDropped: drop => {
                            zone.over = false;
                            root.takeDrop(drop);
                        }
                    }
                }

                Row {
                    width: parent.width
                    spacing: Theme.spacingS

                    DTextField {
                        id: quick
                        width: parent.width - saveButton.width - Theme.spacingS
                        placeholderText: "Gedanke oder Link…"
                        Accessible.name: "Gedanke oder Link"
                    }
                    DButton {
                        id: saveButton
                        text: "Einstecken"
                        enabled: quick.text.trim().length > 0
                        onClicked: {
                            root.save(Shelf.textArgs(quick.text));
                            quick.text = "";
                        }
                    }
                }

                DButton {
                    text: "Zwischenablage einstecken"
                    iconName: "content_paste"
                    onClicked: root.pasteClipboard()
                }

                StyledText {
                    width: parent.width
                    visible: root.status !== ""
                    text: root.status
                    wrapMode: Text.Wrap
                    color: root.statusError ? Theme.error : Theme.surfaceText
                    font.pixelSize: Theme.fontSizeSmall
                    Accessible.role: Accessible.StaticText
                    Accessible.name: root.status
                }

                StyledText {
                    text: "Zuletzt eingesteckt"
                    color: Theme.surfaceText
                    font.pixelSize: Theme.fontSizeMedium
                    font.weight: Font.Medium
                }

                Column {
                    width: parent.width
                    spacing: Theme.spacingXS

                    Repeater {
                        model: root.recent

                        delegate: StyledRect {
                            required property var modelData

                            width: parent.width
                            height: 40
                            radius: Theme.cornerRadiusSmall
                            color: Theme.surfaceContainer

                            Row {
                                anchors.fill: parent
                                anchors.leftMargin: Theme.spacingS
                                anchors.rightMargin: Theme.spacingS
                                spacing: Theme.spacingS

                                DIcon {
                                    anchors.verticalCenter: parent.verticalCenter
                                    name: modelData.icon
                                    size: Theme.iconSizeSmall
                                    color: Theme.surfaceText
                                }
                                StyledText {
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: parent.width - Theme.iconSizeSmall - actions.width - Theme.spacingS * 2
                                    text: modelData.label
                                    elide: Text.ElideRight
                                    color: Theme.surfaceText
                                    font.pixelSize: Theme.fontSizeSmall
                                }
                                Row {
                                    id: actions
                                    anchors.verticalCenter: parent.verticalCenter
                                    spacing: Theme.spacingXS

                                    DButton {
                                        text: "Öffnen"
                                        Accessible.name: "Öffnen: " + modelData.label
                                        onClicked: root.openItem(modelData.id)
                                    }
                                    DButton {
                                        text: modelData.copyable ? "Kopieren" : "Laden"
                                        Accessible.name: (modelData.copyable ? "Kopieren: " : "Herunterladen: ") + modelData.label
                                        onClicked: modelData.copyable ? root.copyItem(modelData.id) : root.downloadItem(modelData.id)
                                    }
                                }
                            }
                        }
                    }
                }

                DButton {
                    text: "Aktualisieren"
                    iconName: "refresh"
                    onClicked: root.refresh()
                }
            }
        }
    }
}
