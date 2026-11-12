// Changing things on the station: its modem's radio, its position, and
// restarting the modem or the station service. Mirrors the desktop Device
// panel's radio controls and Settings → Station & tracker.

import CoreLocation
import SwiftUI
import SpaceNavKit

/// Modem radio controls and restarts, shown in the Station tab.
struct StationControlsSection: View {
    let session: StationSession
    @Environment(Toaster.self) private var toaster
    @State private var profile = 0
    @State private var power = 17
    @State private var busy: Set<String> = []
    @State private var confirmModemRestart = false
    @State private var confirmStationRestart = false

    var body: some View {
        Section {
            Picker("Modem profile", selection: $profile) {
                Text("FLIGHT").tag(0)
                Text("BEACON").tag(1)
            }
            .sensoryFeedback(.selection, trigger: profile)
            ActionRow(title: "Set modem profile (turns auto-follow off)", icon: "dot.radiowaves.forward",
                      busy: busy.contains("Modem profile")) {
                let name = profile == 0 ? "FLIGHT" : "BEACON"
                perform("Modem profile", "set_profile", ["profile": .int(Int64(profile))], success: "Modem on \(name)")
            }
            Toggle("Auto-follow the vehicle's profile", isOn: Binding(
                get: { session.heartbeat?.fields["auto_follow"]?.int64 == 1 },
                set: { on in
                    Haptics.select()
                    perform("Auto-follow", "set_auto_follow", ["enabled": on ? 1 : 0, "vehicle_id": 0],
                            success: on ? "The modem follows the vehicle's profile" : "Auto-follow off")
                }))
            Stepper("Modem TX power \(power) dBm", value: $power, in: 2 ... 20)
                .sensoryFeedback(.selection, trigger: power)
            ActionRow(title: "Set modem TX power", icon: "bolt.horizontal", busy: busy.contains("Modem TX power")) {
                perform("Modem TX power", "set_tx_power", ["dbm": .int(Int64(power))], success: "Modem transmits at \(power) dBm")
            }
            ActionRow(title: "Reset modem counters", icon: "gobackward", busy: busy.contains("Reset counters")) {
                perform("Reset counters", "reset_stats", success: "Modem counters reset")
            }
            ActionRow(title: "Restart modem…", icon: "arrow.counterclockwise", role: .destructive,
                      busy: busy.contains("Restart modem")) { confirmModemRestart = true }
        } header: {
            Text("Modem controls")
        } footer: {
            Text("These change the station's own modem, not the rocket.")
        }
        .disabled(!session.mayCommand || !session.modemConnected)
        .onAppear {
            if let hb = session.heartbeat?.fields {
                profile = Int(hb["profile"]?.int64 ?? 0)
                power = Int(hb["tx_power_dbm"]?.int64 ?? 17)
            }
        }
        .confirmationDialog("Restart the station's modem?", isPresented: $confirmModemRestart, titleVisibility: .visible) {
            Button("Restart modem", role: .destructive) {
                perform("Restart modem", "reboot", success: "The modem is restarting")
            }
        } message: {
            Text("No frames are received for a few seconds while it starts again.")
        }

        Section("Station") {
            NavigationLink { StationPositionView(session: session) } label: {
                Label("Station position…", systemImage: "mappin.and.ellipse")
            }
            ActionRow(title: "Restart station service…", icon: "power", role: .destructive,
                      busy: busy.contains("Restart station")) { confirmStationRestart = true }
                .disabled(!session.mayCommand)
        }
        .confirmationDialog("Restart the ground station service?", isPresented: $confirmStationRestart, titleVisibility: .visible) {
            Button("Restart station", role: .destructive) {
                busy.insert("Restart station")
                Task {
                    await toaster.run("Restart station", success: "Restarting - the app reconnects in a few seconds") {
                        await session.perform("restart station service", "station", ["action": "restart"])
                    }
                    busy.remove("Restart station")
                }
            }
        } message: {
            Text("The app reconnects when it's back (a few seconds). Recording continues in a new file.")
        }
    }

    private func perform(_ label: String, _ request: String, _ fields: [String: JSONValue] = [:], success: String) {
        busy.insert(label)
        Task {
            await toaster.run(label, success: success) {
                await session.perform(label.lowercased(), "device", ["request": .string(request), "fields": .object(fields)])
            }
            busy.remove(label)
        }
    }
}

/// The station's position when it has no GPS fix (or to override the GPS):
/// type it, or take this phone's.
struct StationPositionView: View {
    let session: StationSession
    @Environment(Toaster.self) private var toaster
    @FocusState private var editing: Bool
    @State private var saving = false
    @State private var manual = false
    @State private var lat = ""
    @State private var lon = ""
    @State private var alt = ""
    @State private var loaded = false
    @State private var message: String?
    @State private var locator = PhoneLocation()

    var body: some View {
        Form {
            Section {
                Toggle("Use this position instead of the GPS", isOn: $manual)
                    .sensoryFeedback(.selection, trigger: manual)
                numberField("Latitude", "°", $lat)
                numberField("Longitude", "°", $lon)
                numberField("Altitude", "m MSL", $alt)
                ActionRow(title: "Use this phone's location", icon: "location", busy: locator.busy) {
                    editing = false
                    Task { await usePhoneLocation() }
                }
            } footer: {
                Text("Stand next to the station when you take the phone's location. The station uses its position to work out where to point and to aim the tracker.")
            }
            Section {
                ActionRow(title: "Save to the station", icon: "square.and.arrow.up", busy: saving, action: save)
                    .disabled(!session.mayCommand || !loaded)
                if let message { Text(message).font(.footnote).foregroundStyle(.secondary) }
            }
        }
        .navigationTitle("Station position")
        .scrollDismissesKeyboard(.interactively)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button { editing = false } label: { Image(systemName: "keyboard.chevron.compact.down") }
                    .accessibilityLabel("Hide keyboard")
            }
        }
        .task { await load() }
    }

    private func numberField(_ label: String, _ unit: String, _ text: Binding<String>) -> some View {
        LabeledContent(label) {
            HStack(spacing: 4) {
                TextField(label, text: text)
                    .keyboardType(.numbersAndPunctuation)
                    .focused($editing)
                    .submitLabel(.done)
                    .multilineTextAlignment(.trailing)
                Text(unit).foregroundStyle(.secondary)
            }
        }
    }

    private func load() async {
        // A read, so not shown in the command log.
        guard let r = try? await session.request("settings", ["values": .null]), let s = r["settings"] else {
            message = "Couldn't read the station's settings."
            return
        }
        manual = s["manual_position"]?.bool ?? false
        lat = s["station_lat"]?.double.map { String($0) } ?? ""
        lon = s["station_lon"]?.double.map { String($0) } ?? ""
        alt = s["station_alt_m"]?.double.map { String($0) } ?? ""
        loaded = true
    }

    private func usePhoneLocation() async {
        message = nil
        do {
            let l = try await locator.current()
            lat = String(format: "%.7f", l.coordinate.latitude)
            lon = String(format: "%.7f", l.coordinate.longitude)
            alt = String(format: "%.1f", l.altitude)
            manual = true
            message = String(format: "Accuracy about %.0f m horizontally, %.0f m vertically. Save to send it to the station.",
                             l.horizontalAccuracy, l.verticalAccuracy)
            toaster.show(.success, "Phone location", String(format: "±%.0f m - tap Save to send it", l.horizontalAccuracy))
        } catch {
            message = error.localizedDescription
            toaster.show(.failure, "Phone location", error.localizedDescription)
        }
    }

    private func save() {
        editing = false
        guard let la = Double(lat), let lo = Double(lon), let al = Double(alt), abs(la) <= 90, abs(lo) <= 180 else {
            message = "Latitude, longitude and altitude must be numbers (latitude −90…90, longitude −180…180)."
            toaster.show(.failure, "Not saved", "Check the numbers: latitude −90…90, longitude −180…180.")
            return
        }
        saving = true
        Task {
            let entry = await toaster.run("Station position", success: manual ? "Saved - the station uses this position" : "Saved - the station uses its GPS") {
                await session.perform("set station position", "settings", ["values": [
                    "manual_position": .bool(manual), "station_lat": .double(la), "station_lon": .double(lo), "station_alt_m": .double(al)]])
            }
            message = entry.ok == true ? nil : entry.outcome
            saving = false
        }
    }
}

/// One-shot location of this phone.
@MainActor @Observable
final class PhoneLocation: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var waiting: CheckedContinuation<CLLocation, Error>?
    private(set) var busy = false

    struct Denied: LocalizedError {
        var errorDescription: String? { "Location access is off for SpaceNav: Settings → Privacy & Security → Location Services." }
    }

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyBest
    }

    func current() async throws -> CLLocation {
        busy = true
        defer { busy = false }
        if manager.authorizationStatus == .denied || manager.authorizationStatus == .restricted { throw Denied() }
        return try await withCheckedThrowingContinuation { c in
            waiting = c
            if manager.authorizationStatus == .notDetermined {
                manager.requestWhenInUseAuthorization()
            } else {
                manager.requestLocation()
            }
        }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ m: CLLocationManager) {
        Task { @MainActor in
            guard waiting != nil else { return }
            switch manager.authorizationStatus {
            case .authorizedWhenInUse, .authorizedAlways: manager.requestLocation()
            case .denied, .restricted: finish(.failure(Denied()))
            default: break
            }
        }
    }

    nonisolated func locationManager(_ m: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        let last = locations.last
        Task { @MainActor in if let last { finish(.success(last)) } }
    }

    nonisolated func locationManager(_ m: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in finish(.failure(error)) }
    }

    private func finish(_ result: Result<CLLocation, Error>) {
        waiting?.resume(with: result)
        waiting = nil
    }
}
