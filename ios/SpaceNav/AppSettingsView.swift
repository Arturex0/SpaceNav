// This phone's own settings. "Allow arming on this phone" is off whenever
// the app starts, so a phone handed to a helper can't arm by accident.

import SwiftUI
import SpaceNavKit

enum AppSettings {
    static let allowArmingKey = "allowArming"

    /// Called at launch: arming always starts switched off.
    static func resetForLaunch() {
        UserDefaults.standard.set(false, forKey: allowArmingKey)
    }
}

struct AppSettingsView: View {
    @AppStorage(AppSettings.allowArmingKey) private var allowArming = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Toggle("Allow arming on this phone", isOn: $allowArming)
                        .tint(.red)
                } footer: {
                    Text("Shows the slide-to-arm control in the Control tab. It turns itself off every time the app starts. Arming also needs the vehicle in STANDBY, arm-ready, heard in the last few seconds, and this phone on the station's Wi-Fi.")
                }
                Section("About") {
                    LabeledContent("Version", value: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "?")
                    LabeledContent("Radio protocol", value: "v\(Radio.protoMajor).\(Radio.protoMinor)")
                    LabeledContent("Station protocol", value: "v\(StationProtocol.version)")
                }
            }
            .navigationTitle("App settings")
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}
