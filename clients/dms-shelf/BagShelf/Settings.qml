import QtQuick
import qs.Common
import qs.DCommon.Widgets
import qs.Modules.Plugins

PluginSettings {
    pluginId: "bagShelf"

    StringSetting {
        settingKey: "bagcPath"
        label: "bagc"
        description: "Programm für die Verbindung zur Tasche (pipx install bag-client). Anmelden mit: bagc login --url https://…"
        placeholder: "bagc"
    }

    StringSetting {
        settingKey: "downloadDir"
        label: "Download-Ordner"
        description: "Wohin „Laden“ Originale legt. Leer: der Download-Ordner des Systems."
        placeholder: "~/Downloads"
    }
}
