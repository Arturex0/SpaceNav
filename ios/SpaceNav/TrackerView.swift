// The antenna tracker: where it points, following a vehicle, jogging,
// pointing at a sky direction, homing, enabling and calibrating north (with
// the phone's compass as a helper). Mirrors the desktop Tracker panel
// (app/panels/tracker.py). STOP and EMERGENCY STOP are pinned to the bottom
// so they are always one tap away, whatever is scrolled into view.

import SwiftUI
import SpaceNavKit

struct TrackerView: View {
    let session: StationSession
    let vehicleId: Int?
    @Environment(Toaster.self) private var toaster
    @AppStorage("trackerJogStep") private var step = 5.0
    @State private var pointAz = ""
    @State private var pointEl = ""
    @State private var frontAz = ""
    @State private var busy: Set<String> = []
    @State private var compass = LocationTracker()
    @FocusState private var editing: Bool
    @State private var confirmRestart = false

    private var t: TrackerModel? { session.trackerModel }
    private var canMove: Bool { session.mayCommand && t?.connected == true }
    private var vid: Int { vehicleId ?? session.vehicles.keys.min() ?? 1 }

    var body: some View {
        Group {
            if let t, t.connected {
                List {
                    if !session.mayCommand {
                        Label("This phone may only watch the tracker. Join SpaceNav-GS to move it.", systemImage: "eye")
                            .foregroundStyle(.orange)
                    }
                    statusSection(t)
                    followSection(t)
                    jogSection(t)
                    pointSection
                    setupSection(t)
                }
                .safeAreaInset(edge: .bottom, spacing: 0) { stopBar }
            } else {
                ContentUnavailableView {
                    Label("No tracker", systemImage: "scope")
                } description: {
                    Text("The station has no antenna tracker connected. Plug its Pico into the Pi's USB; it appears here by itself.")
                }
            }
        }
        .navigationTitle("Antenna tracker")
        .navigationBarTitleDisplayMode(.inline)
        .scrollDismissesKeyboard(.interactively)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button { editing = false } label: { Image(systemName: "keyboard.chevron.compact.down") }
                    .accessibilityLabel("Hide keyboard")
            }
        }
        .task { await session.refreshSettings() }
        .onAppear {
            compass.start()
            toaster.bottomInset = 72          // toasts never cover the stop buttons
        }
        .onDisappear {
            compass.stop()
            toaster.bottomInset = 0
        }
        .confirmationDialog("Restart the tracker's controller?", isPresented: $confirmRestart, titleVisibility: .visible) {
            Button("Restart tracker", role: .destructive) { act("Restart tracker", ["action": "reboot"], success: "The tracker is restarting") }
        } message: {
            Text("The motors stop and it reconnects in a few seconds. Home elevation again afterwards.")
        }
    }

    // MARK: Status

    private func statusSection(_ t: TrackerModel) -> some View {
        Section {
            HStack(alignment: .center, spacing: 16) {
                TrackerDial(tracker: t, north: session.trackerNorth)
                VStack(alignment: .leading, spacing: 4) {
                    Text(t.state?.name ?? Fmt.dash)
                        .font(.system(size: 28, weight: .bold, design: .rounded))
                        .foregroundStyle(stateTint(t))
                    if let p = t.pointing(north: session.trackerNorth) {
                        Text(String(format: "Points at %.1f° %@, %.1f° up", p.azimuth, Geo.compassPoint(p.azimuth), p.elevation.noNegativeZero))
                            .font(.subheadline.weight(.medium))
                    }
                    if t.hasFault, let f = t.fault {
                        Text(f.explanation).font(.footnote).foregroundStyle(.red)
                    } else if t.moving, let az = t.azSpeed, let el = t.elSpeed {
                        Text(String(format: "Moving %.1f°/s az, %.1f°/s tilt", az, el)).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, 4)
            HStack(spacing: 8) {
                Chip("Motors", on: t.enabled)
                Chip("Homed", on: t.homed)
                Chip("Drivers", on: t.driversOK)
                if t.follow != nil { Chip("Following", on: true, tint: .blue) }
            }
            Row("Mount", String(format: "az %.2f° · tilt %.2f°", t.az ?? 0, t.el ?? 0))
            if t.moving {
                Row("Target", String(format: "az %.2f° · tilt %.2f°", t.azTarget ?? 0, t.elTarget ?? 0))
            }
        }
    }

    private func stateTint(_ t: TrackerModel) -> Color {
        if t.hasFault { return .red }
        switch t.state {
        case .MOVING?, .HOMING?: return .blue
        case .DISABLED?: return .secondary
        default: return .primary
        }
    }

    // MARK: Follow

    private func followSection(_ t: TrackerModel) -> some View {
        Section {
            if let f = t.follow {
                HStack {
                    Label("Following vehicle \(f)", systemImage: "scope").font(.headline)
                    Spacer()
                    Button("Stop following") {
                        act("Stop following", ["action": "follow", "vehicle": 0], success: "The tracker stays where it is")
                    }
                    .buttonStyle(.bordered).buttonBorderShape(.capsule)
                }
                if !t.followNote.isEmpty {
                    Label(t.followNote, systemImage: "exclamationmark.triangle").font(.footnote).foregroundStyle(.orange)
                } else if let az = t.aimAzimuth, let el = t.aimElevation {
                    Row("Aiming at", String(format: "%.1f° %@, %.1f° up", az, Geo.compassPoint(az), el)
                        + (t.aimRange.map { ", \(Geo.formatDistance($0)) away" } ?? ""))
                }
            } else {
                CommandTile(label: "Follow vehicle \(vid)", icon: "scope", busy: busy.contains("Follow"), wide: true) {
                    act("Follow", ["action": "follow", "vehicle": .int(Int64(vid))], success: "The tracker follows vehicle \(vid)")
                }
                .listRowInsets(EdgeInsets(top: 10, leading: 12, bottom: 10, trailing: 12))
            }
        } header: {
            Text("Follow")
        } footer: {
            Text("Needs elevation homed, the station's position and a recent GPS fix from the vehicle. Any manual move stops following.")
        }
        .disabled(!canMove)
    }

    // MARK: Jog

    private func jogSection(_ t: TrackerModel) -> some View {
        Section {
            Picker("Step", selection: $step) {
                ForEach([0.5, 1, 5, 15, 45], id: \.self) { s in
                    Text(s < 1 ? "0.5°" : "\(Int(s))°").tag(s)
                }
            }
            .pickerStyle(.segmented)
            .sensoryFeedback(.selection, trigger: step)
            Grid(horizontalSpacing: 10, verticalSpacing: 10) {
                GridRow {
                    jog("Left", icon: "arrow.counterclockwise", axis: "az", sign: -1)
                    jog("Tilt −", icon: "arrow.up.left", axis: "el", sign: -1)
                    jog("Tilt +", icon: "arrow.up.right", axis: "el", sign: 1)
                    jog("Right", icon: "arrow.clockwise", axis: "az", sign: 1)
                }
            }
            .padding(.vertical, 4)
        } header: {
            Text("Jog")
        } footer: {
            Text("Left / Right turn the azimuth (seen from above). Tilt leans the antenna: 0° is straight up, ±90° the horizons.")
        }
        .disabled(!canMove || !(t.enabled))
    }

    private func jog(_ label: String, icon: String, axis: String, sign: Double) -> some View {
        CommandTile(label: label, icon: icon, busy: false) {
            let deg = sign * step
            act("Jog", ["action": "jog", "axis": .string(axis), "deg": .double(deg)],
                success: String(format: "%@ %+.1f°", axis == "az" ? "Azimuth" : "Tilt", deg), quiet: true)
        }
    }

    // MARK: Point

    private var pointSection: some View {
        Section {
            HStack(spacing: 10) {
                numberField("Azimuth °", $pointAz)
                numberField("Elevation °", $pointEl)
                Button {
                    editing = false
                    guard let az = Double(pointAz), let el = Double(pointEl), (-5 ... 90).contains(el) else {
                        toaster.show(.failure, "Point at", "Azimuth in degrees from true north, elevation −5…90° above the horizon.")
                        return
                    }
                    act("Point at", ["action": "point", "az": .double(az), "el": .double(el)],
                        success: String(format: "Turning to %.1f° %@, %.1f° up", az, Geo.compassPoint(az), el))
                } label: {
                    Image(systemName: "location.north.line.fill")
                        .font(.body.weight(.semibold))
                        .frame(width: 44, height: 36)
                        .background(Capsule().fill(Color.accentColor.opacity(0.15)))
                }
                .buttonStyle(PressableStyle())
                .accessibilityLabel("Point there")
            }
            if let p = vehicleBearingFromStation() {
                ActionRow(title: String(format: "Point at vehicle %d now (%.0f°, %.0f° up)", vid, p.az, p.el), icon: "scope") {
                    act("Point at", ["action": "point", "az": .double(p.az), "el": .double(max(p.el, -2))],
                        success: "Turning to vehicle \(vid)")
                }
            }
        } header: {
            Text("Point at a direction")
        } footer: {
            Text("A sky direction: azimuth from true north, elevation above the horizon. Uses the north calibration.")
        }
        .disabled(!canMove)
    }

    private func vehicleBearingFromStation() -> (az: Double, el: Double)? {
        guard let p = session.status?["pointing"]?[String(vid)],
              let az = p["azimuth_deg"]?.double, let el = p["elevation_deg"]?.double else { return nil }
        return (az, el)
    }

    // MARK: Setup

    private func setupSection(_ t: TrackerModel) -> some View {
        Section {
            // An explicit action, not a switch: the tracker's state arrives
            // with a delay, and the button always says what it will do.
            if t.enabled {
                ActionRow(title: "Turn motors off", icon: "bolt.slash", busy: busy.contains("Motors off")) {
                    act("Motors off", ["action": "enable", "enabled": false], success: "Motors off - it can be turned by hand")
                }
            } else {
                ActionRow(title: t.hasFault ? "Turn motors on (clears the fault)" : "Turn motors on", icon: "bolt.fill",
                          busy: busy.contains("Motors on")) {
                    act("Motors on", ["action": "enable", "enabled": true], success: t.hasFault ? "Motors on, fault cleared" : "Motors on")
                }
            }
            ActionRow(title: "Home elevation", icon: "house", busy: busy.contains("Home")) {
                act("Home", ["action": "home"], success: "Homing - it finds the switch, then stops")
            }

            VStack(alignment: .leading, spacing: 10) {
                Label("Calibrate north", systemImage: "location.north.circle").font(.headline)
                Text("Turn the mount's front toward something whose true azimuth you know, or hold this phone with its top pointing the same way as the front, then save.")
                    .font(.footnote).foregroundStyle(.secondary)
                HStack(spacing: 10) {
                    numberField("Front faces °", $frontAz)
                    Button {
                        guard let h = compass.heading else { return }
                        let deg = (h.truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360)
                        frontAz = String(format: "%.1f", deg)
                        Haptics.select()
                    } label: {
                        Label(compass.heading.map { String(format: "Phone %.0f°", ($0.truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360)) } ?? "No compass",
                              systemImage: "iphone.gen3")
                            .font(.subheadline.weight(.medium))
                    }
                    .buttonStyle(.bordered).buttonBorderShape(.capsule)
                    .disabled(compass.heading == nil)
                }
                if let acc = compass.headingAccuracy {
                    Text(String(format: "Phone compass ±%.0f°. Keep it away from the motors and metal; use it as a starting point.", acc))
                        .font(.caption).foregroundStyle(.secondary)
                }
                Text(String(format: "Now: the front faces %.1f° (north offset %.1f°).",
                            ((t.az ?? 0) + session.trackerNorth).truncatingRemainder(dividingBy: 360).magnitude, session.trackerNorth))
                    .font(.caption).foregroundStyle(.secondary)
                Button {
                    editing = false
                    guard let v = Double(frontAz) else {
                        toaster.show(.failure, "Calibrate north", "Enter the true azimuth the front faces, 0…360°.")
                        return
                    }
                    act("Calibrate north", ["action": "calibrate_north", "true_az": .double(v)],
                        success: String(format: "The front faces %.1f° - saved on the station", v)) {
                        Task { await session.refreshSettings() }
                    }
                } label: {
                    Text("Save calibration").frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .disabled(frontAz.isEmpty || busy.contains("Calibrate north"))
            }
            .padding(.vertical, 4)

            ActionRow(title: "Restart tracker…", icon: "arrow.counterclockwise", role: .destructive) { confirmRestart = true }
        } header: {
            Text("Setup")
        } footer: {
            Text("All motor and driver settings are in the desktop app (Settings → Station & tracker).")
        }
        .disabled(!canMove)
    }

    // MARK: Stop bar

    private var stopBar: some View {
        HStack(spacing: 10) {
            Button {
                act("Stop", ["action": "stop", "emergency": false], success: "Stopping smoothly", quiet: true)
            } label: {
                Label("Stop", systemImage: "stop.fill")
                    .font(.headline)
                    .frame(width: 104, height: 50)
                    .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.orange.opacity(0.18)))
                    .foregroundStyle(.orange)
            }
            Button {
                UIImpactFeedbackGenerator(style: .heavy).impactOccurred(intensity: 1)
                act("EMERGENCY STOP", ["action": "stop", "emergency": true], success: "Motors off. Turn them on to clear it.")
            } label: {
                Label("EMERGENCY STOP", systemImage: "exclamationmark.octagon.fill")
                    .font(.headline)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
                    .frame(maxWidth: .infinity, minHeight: 50)
                    .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.red))
                    .foregroundStyle(.white)
            }
        }
        .buttonStyle(PressableStyle(scale: 0.96))
        .disabled(!canMove)
        .padding(.horizontal, 16)
        .padding(.top, 10)
        .padding(.bottom, 8)
        .background(.bar)
    }

    // MARK: Helpers

    private func numberField(_ label: String, _ text: Binding<String>) -> some View {
        TextField(label, text: text)
            .keyboardType(.numbersAndPunctuation)
            .focused($editing)
            .submitLabel(.done)
            .padding(.horizontal, 12).padding(.vertical, 8)
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color(.tertiarySystemFill)))
    }

    /// Sends a tracker action with a toast. `quiet`: no pending toast (jog, stop), only the outcome.
    private func act(_ label: String, _ fields: [String: JSONValue], success: String, quiet: Bool = false,
                     then: @escaping @MainActor () -> Void = {}) {
        busy.insert(label)
        Task {
            if quiet {
                let entry = await session.perform(label.lowercased(), "tracker", fields)
                if entry.ok == true { Haptics.tap() } else { toaster.show(.failure, label, entry.outcome ?? "Failed") }
            } else {
                await toaster.run(label, success: success) {
                    await session.perform(label.lowercased(), "tracker", fields)
                }
            }
            busy.remove(label)
            then()
        }
    }
}

/// A top-down dial: where the antenna points (true azimuth), and how high.
struct TrackerDial: View {
    let tracker: TrackerModel
    let north: Double

    var body: some View {
        let p = tracker.pointing(north: north)
        ZStack {
            Circle().fill(Color.accentColor.opacity(0.08))
            Circle().strokeBorder(Color.secondary.opacity(0.3), lineWidth: 1)
            // Elevation: the dot moves toward the centre as the antenna looks up.
            ForEach(["N", "E", "S", "W"].indices, id: \.self) { i in
                Text(["N", "E", "S", "W"][i]).font(.system(size: 9, weight: .bold)).foregroundStyle(.secondary)
                    .offset(y: -38).rotationEffect(.degrees(Double(i) * 90))
            }
            if let p {
                let r = 32 * (1 - p.elevation / 90)
                Capsule().fill(Color.accentColor.opacity(0.35)).frame(width: 3, height: r)
                    .offset(y: -r / 2).rotationEffect(.degrees(p.azimuth))
                Circle().fill(tracker.hasFault ? Color.red : Color.accentColor).frame(width: 12, height: 12)
                    .offset(y: -r).rotationEffect(.degrees(p.azimuth))
            }
        }
        .frame(width: 88, height: 88)
        .animation(.easeOut(duration: 0.12), value: p?.azimuth)
        .accessibilityHidden(true)
    }
}

/// A small on/off status pill.
struct Chip: View {
    let title: String
    let on: Bool
    var tint: Color = .green

    init(_ title: String, on: Bool, tint: Color = .green) {
        self.title = title
        self.on = on
        self.tint = tint
    }

    var body: some View {
        HStack(spacing: 4) {
            Image(systemName: on ? "checkmark.circle.fill" : "xmark.circle.fill")
            Text(title)
        }
        .font(.caption.weight(.semibold))
        .padding(.horizontal, 8).padding(.vertical, 4)
        .foregroundStyle(on ? tint : .red)
        .background(Capsule().fill((on ? tint : .red).opacity(0.12)))
    }
}

extension Double {
    /// Rounds away a tiny negative value so it doesn't print as "-0.0".
    var noNegativeZero: Double { abs(self) < 0.05 ? 0 : self }
}
