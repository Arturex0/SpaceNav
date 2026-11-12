// SpaceNav for iPhone. Phase 0: the app shell. It finds ground stations on
// the local network (which also triggers iOS's Local Network permission
// prompt) and shows which protocol versions it speaks. The station link and
// screens come in phase 2 (docs/ios-app-plan.md).

import SwiftUI
import SpaceNavKit

@main
struct SpaceNavApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

struct ContentView: View {
    @State private var browser = StationBrowser()

    var body: some View {
        NavigationStack {
            List {
                Section("Ground stations on this network") {
                    if browser.stations.isEmpty {
                        Label(browser.problem ?? "Looking…", systemImage: "antenna.radiowaves.left.and.right")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(browser.stations, id: \.self) { name in
                        Label(name, systemImage: "dot.radiowaves.up.forward")
                    }
                }
                Section("This app") {
                    LabeledContent("Radio protocol", value: "v\(Radio.protoMajor).\(Radio.protoMinor)")
                    LabeledContent("Device link protocol", value: "v\(DeviceLink.protoMajor).\(DeviceLink.protoMinor)")
                }
            }
            .navigationTitle("SpaceNav")
        }
        .onAppear { browser.start() }
        .onDisappear { browser.stop() }
    }
}

#Preview {
    ContentView()
}
