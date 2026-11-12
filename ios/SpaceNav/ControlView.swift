// Commands to the vehicle, through the station (which signs and sends them).
// Mirrors the desktop Commands panel (app/panels/commands.py). Arming is a
// slide-to-arm control, shown only when "Allow arming on this phone" is on
// (App settings) and blocked, with the reason, unless the pre-arm checks pass.

import SwiftUI
import SpaceNavKit

struct ControlView: View {
    let session: StationSession
    @Binding var vehicleId: Int?
    @AppStorage(AppSettings.allowArmingKey) private var allowArming = false
    @State private var beaconSeconds = 5
    @State private var sensor = "gnss"
    @State private var radioProfile = "flight"
    @State private var radioPower = 17
    @State private var typed = ""
    @State private var confirm: Confirmation?
    @State private var showSettings = false

    struct Confirmation: Identifiable {
        let id = UUID()
        let title: String
        let message: String
        let button: String
        let words: [String]
    }

    private var vid: Int { vehicleId ?? session.vehicles.keys.min() ?? 1 }

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            List {
                if !session.mayCommand {
                    Section {
                        Label("This phone may only watch. Join the station's Wi-Fi (SpaceNav-GS) to send commands.",
                              systemImage: "eye")
                            .foregroundStyle(.orange)
                    }
                }
                Section {
                    if session.vehicles.count > 1 {
                        Picker("Vehicle", selection: $vehicleId) {
                            ForEach(session.vehicles.keys.sorted(), id: \.self) { Text("Vehicle \($0)").tag(Int?.some($0)) }
                        }
                    }
                    grid
                } header: {
                    Text("Commands to vehicle \(vid)")
                }
                settingsSection
                armSection(now: context.date.timeIntervalSince1970)
                logSection
            }
        }
        .navigationTitle("Control")
        .alert(item: $confirm) { c in
            Alert(title: Text(c.title), message: Text(c.message),
                  primaryButton: .destructive(Text(c.button)) { send(c.words) },
                  secondaryButton: .cancel())
        }
        .sheet(isPresented: $showSettings) { AppSettingsView() }
    }

    private var grid: some View {
        let buttons: [(String, [String])] = [
            ("Ping", ["ping"]), ("Request status", ["status"]), ("Request ID", ["id"]),
            ("Locate on", ["locate", "on"]), ("Locate off", ["locate", "off"]), ("Save config", ["save-config"]),
        ]
        return LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 8)], spacing: 8) {
            ForEach(buttons, id: \.0) { label, words in
                Button(label) { send(words) }
                    .buttonStyle(.bordered)
                    .frame(maxWidth: .infinity)
            }
            Button("Disarm") { send(["disarm"]) }
                .buttonStyle(.borderedProminent).tint(.green)
            Button("Restart vehicle…") {
                confirm = Confirmation(title: "Restart the flight computer?",
                                       message: "It restarts by radio. Only accepted in STANDBY.",
                                       button: "Restart", words: ["reboot"])
            }
            .buttonStyle(.bordered).tint(.red)
        }
        .disabled(!session.mayCommand)
        .padding(.vertical, 4)
    }

    private var settingsSection: some View {
        Section("Vehicle settings") {
            Stepper("Beacon every \(beaconSeconds) s", value: $beaconSeconds, in: 1 ... 3600)
            Button("Set beacon interval (after landing)") { send(["beacon", "\(beaconSeconds)"]) }

            Picker("Reset sensor", selection: $sensor) {
                ForEach(["gnss", "radio", "imu"], id: \.self) { Text($0.uppercased()).tag($0) }
            }
            Button("Reset \(sensor.uppercased())") { send(["reset", sensor]) }

            Picker("Vehicle radio profile", selection: $radioProfile) {
                Text("FLIGHT").tag("flight")
                Text("BEACON").tag("beacon")
            }
            Stepper("Vehicle TX power \(radioPower) dBm", value: $radioPower, in: 2 ... 20)
            Button("Switch vehicle radio…") {
                confirm = Confirmation(title: "Switch the vehicle's radio?",
                                       message: "Vehicle \(vid) moves to \(radioProfile.uppercased()) at \(radioPower) dBm. The station's modem follows if auto-follow is on.",
                                       button: "Switch", words: ["radio", radioProfile, "\(radioPower)"])
            }

            HStack {
                TextField("Or type a command, e.g. locate on", text: $typed)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .onSubmit(sendTyped)
                Button("Send", action: sendTyped).disabled(typed.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .disabled(!session.mayCommand)
    }

    @ViewBuilder
    private func armSection(now: Double) -> some View {
        Section {
            if !allowArming {
                Text("Arming is off on this phone.")
                    .foregroundStyle(.secondary)
                Button("Turn it on in App settings…") { showSettings = true }
            } else {
                let blockers = ArmCheck.blockers(session: session, vehicleId: vid, now: now)
                if blockers.isEmpty {
                    SlideToConfirm(title: "slide to ARM vehicle \(vid)") { send(["arm"]) }
                        .listRowInsets(EdgeInsets(top: 8, leading: 8, bottom: 8, trailing: 8))
                    Text("Only arm when the rocket is on the pad and everyone is clear.")
                        .font(.footnote).foregroundStyle(.secondary)
                } else {
                    ForEach(blockers, id: \.self) { b in
                        Label(b, systemImage: "xmark.octagon").foregroundStyle(.red)
                    }
                }
            }
        } header: {
            Text("Arm")
        }
    }

    private var logSection: some View {
        Section("Sent from this phone") {
            if session.commandLog.isEmpty {
                Text("Nothing yet").foregroundStyle(.secondary)
            }
            ForEach(session.commandLog.reversed()) { e in
                HStack(alignment: .firstTextBaseline) {
                    Image(systemName: e.ok == nil ? "hourglass" : e.ok! ? "checkmark.circle.fill" : "xmark.circle.fill")
                        .foregroundStyle(e.ok == nil ? Color.secondary : e.ok! ? Color.green : Color.red)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(e.what).font(.subheadline.weight(.medium))
                        Text("\(Date(timeIntervalSince1970: e.t).formatted(date: .omitted, time: .standard))  \(e.outcome ?? "waiting for the answer…")")
                            .font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
        }
    }

    private func send(_ words: [String]) {
        let v = vid
        Task { await session.run(vehicle: v, words: words) }
    }

    private func sendTyped() {
        let words = typed.split(separator: " ").map(String.init)
        guard !words.isEmpty else { return }
        if words[0].lowercased() == "arm" {
            typed = ""
            session.noteLocally("Type-to-arm isn't allowed - use the slide control in the Arm section.")
            return
        }
        typed = ""
        send(words)
    }
}
