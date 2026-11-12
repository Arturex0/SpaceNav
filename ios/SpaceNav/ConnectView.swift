// Picking a ground station: one found on the network, or an address.

import SwiftUI
import SpaceNavKit

struct ConnectView: View {
    let connect: (String) -> Void
    @State private var browser = StationBrowser()
    @AppStorage("lastAddress") private var address = StationProtocol.defaultAddress
    @State private var resolving: String?
    @State private var resolveError: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    if browser.stations.isEmpty {
                        Label(browser.problem ?? "Looking for stations…", systemImage: "antenna.radiowaves.left.and.right")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(browser.stations) { s in
                        Button {
                            Task { await pick(s) }
                        } label: {
                            HStack {
                                Label(s.name, systemImage: "dot.radiowaves.up.forward")
                                Spacer()
                                if resolving == s.name { ProgressView() }
                            }
                        }
                        .disabled(resolving != nil)
                    }
                    if let resolveError {
                        Text(resolveError).font(.footnote).foregroundStyle(.red)
                    }
                } header: {
                    Text("Ground stations on this network")
                }

                Section {
                    TextField("Address", text: $address)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .onSubmit(connectToAddress)
                    Button("Connect", action: connectToAddress)
                        .disabled(address.trimmingCharacters(in: .whitespaces).isEmpty)
                } header: {
                    Text("Or connect by address")
                } footer: {
                    Text("On the station's Wi-Fi (SpaceNav-GS) its address is \(StationProtocol.defaultAddress). Being on that network is also what lets you send commands.")
                }

                Section("This app") {
                    LabeledContent("Radio protocol", value: "v\(Radio.protoMajor).\(Radio.protoMinor)")
                    LabeledContent("Station protocol", value: "v\(StationProtocol.version)")
                }
            }
            .navigationTitle("SpaceNav")
        }
        .onAppear { browser.start() }
        .onDisappear { browser.stop() }
    }

    private func connectToAddress() {
        let a = address.trimmingCharacters(in: .whitespaces)
        guard !a.isEmpty else { return }
        connect(a)
    }

    private func pick(_ s: StationBrowser.Found) async {
        resolving = s.name
        resolveError = nil
        defer { resolving = nil }
        guard let a = await StationBrowser.resolve(s.endpoint) else {
            resolveError = "Couldn't reach \(s.name). Try its address instead."
            return
        }
        address = a
        connect(a)
    }
}
