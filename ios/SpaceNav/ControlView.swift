// Commands to the vehicle, through the station (which signs and sends them).
// Mirrors the desktop Commands panel (app/panels/commands.py).
//
// Layout: a grid of equal command tiles; vehicle settings as rows; the Arm
// section with slide-to-arm (only when "Allow arming on this phone" is on and
// the pre-arm checks pass) and, once armed, slide-back-to-disarm; then the
// log of what this phone sent. Every action shows a toast with its outcome.

import SwiftUI
import SpaceNavKit

struct ControlView: View {
    let session: StationSession
    @Binding var vehicleId: Int?
    @Environment(Toaster.self) private var toaster
    @AppStorage(AppSettings.allowArmingKey) private var allowArming = false
    @AppStorage("beaconSeconds") private var beaconSeconds = 5
    @AppStorage("resetSensor") private var sensor = "gnss"
    @AppStorage("vehicleRadioProfile") private var radioProfile = "flight"
    @AppStorage("vehicleRadioPower") private var radioPower = 17
    @State private var typed = ""
    @FocusState private var typing: Bool
    @State private var busy: Set<String> = []
    @State private var confirm: Confirmation?
    @State private var showSettings = false
    @State private var armSentAt: Date?

    struct Confirmation: Identifiable {
        let id = UUID()
        let title: String
        let message: String
        let button: String
        let label: String
        let words: [String]
    }

    struct Tile: Identifiable {
        let label: String
        let icon: String
        let words: [String]
        var id: String { label }
    }

    private let tiles = [
        Tile(label: "Ping", icon: "dot.radiowaves.left.and.right", words: ["ping"]),
        Tile(label: "Status", icon: "waveform.path.ecg", words: ["status"]),
        Tile(label: "Identity", icon: "person.text.rectangle", words: ["id"]),
        Tile(label: "Buzzer on", icon: "bell.and.waves.left.and.right", words: ["locate", "on"]),
        Tile(label: "Buzzer off", icon: "bell.slash", words: ["locate", "off"]),
        Tile(label: "Save config", icon: "square.and.arrow.down", words: ["save-config"]),
    ]

    private var vid: Int { vehicleId ?? session.vehicles.keys.min() ?? 1 }

    /// From the newest STATUS (sys_flags CAMERA_ON); nil before one arrives.
    private var cameraOn: Bool? {
        (session.vehicles[vid]?.latest["status"]?.message as? Radio.StatusMsg)
            .map { Radio.SysFlags($0.sysFlags).contains(.CAMERA_ON) }
    }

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
                commandsSection
                settingsSection
                armSection(now: context.date)
                logSection
            }
        }
        .navigationTitle("Control")
        .scrollDismissesKeyboard(.interactively)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button { typing = false } label: { Image(systemName: "keyboard.chevron.compact.down") }
                    .accessibilityLabel("Hide keyboard")
            }
        }
        .alert(item: $confirm) { c in
            Alert(title: Text(c.title), message: Text(c.message),
                  primaryButton: .destructive(Text(c.button)) { send(c.label, c.words) },
                  secondaryButton: .cancel())
        }
        .sheet(isPresented: $showSettings) { AppSettingsView() }
    }

    // MARK: Commands

    private var commandsSection: some View {
        Section {
            if session.vehicles.count > 1 {
                Picker("Vehicle", selection: $vehicleId) {
                    ForEach(session.vehicles.keys.sorted(), id: \.self) { Text("Vehicle \($0)").tag(Int?.some($0)) }
                }
                .sensoryFeedback(.selection, trigger: vehicleId)
            }
            VStack(spacing: 10) {
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 3), spacing: 10) {
                    ForEach(tiles) { t in
                        CommandTile(label: t.label, icon: t.icon, busy: busy.contains(t.label)) { send(t.label, t.words) }
                    }
                }
                HStack(spacing: 10) {
                    CommandTile(label: "Camera on", icon: "video.fill", tint: cameraOn == true ? .green : .accentColor,
                                busy: busy.contains("Camera on"), wide: true) {
                        send("Camera on", ["camera", "on"], success: "Vehicle \(vid)'s camera is on")
                    }
                    CommandTile(label: "Camera off", icon: "video.slash", busy: busy.contains("Camera off"), wide: true) {
                        send("Camera off", ["camera", "off"], success: "Vehicle \(vid)'s camera is off")
                    }
                }
                // Always shown (no layout jump): the camera state from the rocket's last STATUS.
                Label(cameraOn.map { $0 ? "Camera recording (GPIO9 high)" : "Camera off" } ?? "Camera: no STATUS yet",
                      systemImage: cameraOn == true ? "record.circle" : "circle")
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(cameraOn == true ? Color.red : Color.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                CommandTile(label: "Restart vehicle…", icon: "arrow.counterclockwise", tint: .red,
                            busy: busy.contains("Restart vehicle"), wide: true) {
                    confirm = Confirmation(title: "Restart the flight computer?",
                                           message: "It restarts by radio. Only accepted in STANDBY.",
                                           button: "Restart", label: "Restart vehicle", words: ["reboot"])
                }
            }
            .padding(.vertical, 6)
            .listRowInsets(EdgeInsets(top: 8, leading: 12, bottom: 8, trailing: 12))
            .disabled(!session.mayCommand)
        } header: {
            Text("Commands to vehicle \(vid)")
        }
    }

    // MARK: Vehicle settings

    private var settingsSection: some View {
        Section("Vehicle settings") {
            Stepper("Beacon every \(beaconSeconds) s", value: $beaconSeconds, in: 1 ... 3600)
                .sensoryFeedback(.selection, trigger: beaconSeconds)
            ActionRow(title: "Set beacon interval (after landing)", icon: "timer", busy: busy.contains("Beacon interval")) {
                send("Beacon interval", ["beacon", "\(beaconSeconds)"], success: "Beacon every \(beaconSeconds) s")
            }

            Picker("Sensor", selection: $sensor) {
                ForEach(["gnss", "radio", "imu", "baro"], id: \.self) { Text($0.uppercased()).tag($0) }
            }
            .sensoryFeedback(.selection, trigger: sensor)
            ActionRow(title: "Reset \(sensor.uppercased())", icon: "arrow.triangle.2.circlepath",
                      busy: busy.contains("Reset \(sensor.uppercased())")) {
                send("Reset \(sensor.uppercased())", ["reset", sensor])
            }

            Picker("Vehicle radio profile", selection: $radioProfile) {
                Text("FLIGHT").tag("flight")
                Text("BEACON").tag("beacon")
            }
            .sensoryFeedback(.selection, trigger: radioProfile)
            Stepper("Vehicle TX power \(radioPower) dBm", value: $radioPower, in: 2 ... 20)
                .sensoryFeedback(.selection, trigger: radioPower)
            ActionRow(title: "Switch vehicle radio…", icon: "antenna.radiowaves.left.and.right",
                      busy: busy.contains("Vehicle radio")) {
                confirm = Confirmation(title: "Switch the vehicle's radio?",
                                       message: "Vehicle \(vid) moves to \(radioProfile.uppercased()) at \(radioPower) dBm. The station's modem follows if auto-follow is on.",
                                       button: "Switch", label: "Vehicle radio", words: ["radio", radioProfile, "\(radioPower)"])
            }

            HStack {
                TextField("Type a command, e.g. locate on", text: $typed)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.send)
                    .focused($typing)
                    .onSubmit(sendTyped)
                Button(action: sendTyped) {
                    Image(systemName: "paperplane.fill")
                        .font(.body.weight(.semibold))
                        .padding(8)
                        .background(Circle().fill(Color.accentColor.opacity(0.15)))
                }
                .buttonStyle(PressableStyle())
                .disabled(typed.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .disabled(!session.mayCommand)
    }

    // MARK: Arm / disarm

    @ViewBuilder
    private func armSection(now: Date) -> some View {
        let v = session.vehicles[vid]
        let armed = v?.state == Radio.FlightState.ARMED.rawValue
        let waiting = armSentAt.map { now.timeIntervalSince($0) < 6 } ?? false
        Section {
            if armed {
                if session.mayCommand && session.connection == .connected {
                    SlideToConfirm(title: "slide back to DISARM", tint: .green, direction: .left) {
                        armSentAt = nil
                        send("Disarm", ["disarm"], success: "Vehicle \(vid) disarmed")
                    }
                    .listRowInsets(EdgeInsets(top: 8, leading: 8, bottom: 8, trailing: 8))
                    Label("Vehicle \(vid) is ARMED", systemImage: "exclamationmark.triangle.fill")
                        .font(.subheadline.weight(.semibold)).foregroundStyle(.red)
                } else {
                    Label("Vehicle \(vid) is ARMED. Join the station's Wi-Fi to disarm.", systemImage: "exclamationmark.triangle.fill")
                        .foregroundStyle(.red)
                }
            } else if busy.contains("Arm") || waiting {
                HStack(spacing: 12) {
                    ProgressView()
                    Text(busy.contains("Arm") ? "Arming vehicle \(vid)… waiting for its answer"
                                              : "Armed - waiting for the vehicle's next status")
                        .foregroundStyle(.secondary)
                }
            } else if !allowArming {
                Text("Arming is off on this phone.").foregroundStyle(.secondary)
                ActionRow(title: "Turn it on in App settings…", icon: "gearshape") { showSettings = true }
            } else {
                let blockers = ArmCheck.blockers(session: session, vehicleId: vid, now: now.timeIntervalSince1970)
                if blockers.isEmpty {
                    SlideToConfirm(title: "slide to ARM vehicle \(vid)") {
                        armSentAt = nil
                        send("Arm", ["arm"], pending: "Two-step arming with vehicle \(vid)…", success: "Vehicle \(vid) armed") { ok in
                            if ok { armSentAt = Date() }
                        }
                    }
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
        } footer: {
            if allowArming && !armed { Text("Arming is allowed on this phone (App settings).") }
        }
        .animation(.easeInOut(duration: 0.25), value: armed)
    }

    // MARK: Log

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

    // MARK: Sending

    private func send(_ label: String, _ words: [String], pending: String? = nil, success: String? = nil,
                      then: @escaping @MainActor (Bool) -> Void = { _ in }) {
        let v = vid
        busy.insert(label)
        Task {
            let entry = await toaster.run(label, pending: pending ?? "Sending to vehicle \(v)…", success: success) {
                await session.run(vehicle: v, words: words)
            }
            busy.remove(label)
            then(entry.ok == true)
        }
    }

    private func sendTyped() {
        let words = typed.split(separator: " ").map(String.init)
        guard !words.isEmpty else { return }
        typing = false
        typed = ""
        if words[0].lowercased() == "arm" {
            session.noteLocally("arm (typed)")
            toaster.show(.failure, "Not sent", "Arming only works with the slide control in the Arm section.")
            return
        }
        send(words.joined(separator: " "), words)
    }
}

/// One command: an icon over a short label on a tinted, equal-size tile.
struct CommandTile: View {
    let label: String
    let icon: String
    var tint: Color = .accentColor
    var busy = false
    var wide = false
    let action: () -> Void
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        Button(action: action) {
            Group {
                if wide {
                    HStack(spacing: 8) { symbol; title }
                        .frame(maxWidth: .infinity, minHeight: 46)
                } else {
                    VStack(spacing: 6) { symbol; title }
                        .frame(maxWidth: .infinity, minHeight: 74)
                }
            }
            .foregroundStyle(enabled ? tint : .secondary)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous)
                .fill((enabled ? tint : .secondary).opacity(0.12)))
            .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        }
        .buttonStyle(PressableStyle())
        .disabled(busy)
        .accessibilityLabel(label)
    }

    private var symbol: some View {
        ZStack {
            Image(systemName: icon)
                .font(.title3.weight(.semibold))
                .opacity(busy ? 0 : 1)
            if busy { ProgressView().tint(tint) }
        }
        .frame(height: 24)
    }

    private var title: some View {
        Text(label)
            .font(.footnote.weight(.semibold))
            .lineLimit(1)
            .minimumScaleFactor(0.8)
    }
}
