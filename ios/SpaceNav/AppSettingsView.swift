// This phone's own settings, kept between app starts.

import SwiftUI
import SpaceNavKit

enum AppSettings {
    static let allowArmingKey = "allowArming"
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
                        .sensoryFeedback(.impact(weight: .medium), trigger: allowArming)
                } footer: {
                    Text("Shows the slide-to-arm control in the Control tab. It stays on until you turn it off, also after the app restarts, so turn it off before handing the phone to someone else. Arming also needs the vehicle in STANDBY, arm-ready, heard in the last few seconds, and this phone on the station's Wi-Fi.")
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
