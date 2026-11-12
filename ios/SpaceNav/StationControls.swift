// Changing things on the station: its modem's radio, its position, and
// restarting the modem or the station service. Mirrors the desktop Device
// panel's radio controls and Settings → Station & tracker.

import CoreLocation
import SwiftUI
import SpaceNavKit

/// Modem radio controls and restarts, shown in the Station tab.
struct StationControlsSection: View {
    let session: StationSession
    @State private var profile = 0
    @State private var power = 17
    @State private var confirmModemRestart = false
    @State private var confirmStationRestart = false

    var body: some View {
        Section {
            Picker("Modem profile", selection: $profile) {
                Text("FLIGHT").tag(0)
                Text("BEACON").tag(1)
            }
            Button("Set modem profile (turns auto-follow off)") {
                perform("modem profile \(profile == 0 ? "FLIGHT" : "BEACON")", "set_profile", ["profile": .int(Int64(profile))])
            }
            Toggle("Auto-follow the vehicle's profile", isOn: Binding(
                get: { session.heartbeat?.fields["auto_follow"]?.int64 == 1 },
                set: { on in perform("modem auto-follow \(on ? "on" : "off")", "set_auto_follow",
                                     ["enabled": on ? 1 : 0, "vehicle_id": 0]) }))
            Stepper("Modem TX power \(power) dBm", value: $power, in: 2 ... 20)
            Button("Set modem TX power") { perform("modem power \(power) dBm", "set_tx_power", ["dbm": .int(Int64(power))]) }
            Button("Reset modem counters") { perform("reset modem counters", "reset_stats") }
            Button("Restart modem…", role: .destructive) { confirmModemRestart = true }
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
            Button("Restart modem", role: .destructive) { perform("restart modem", "reboot") }
        } message: {
            Text("No frames are received for a few seconds while it starts again.")
        }

        Section("Station") {
            NavigationLink("Station position…") { StationPositionView(session: session) }
            Button("Restart station service…", role: .destructive) { confirmStationRestart = true }
                .disabled(!session.mayCommand)
        }
        .confirmationDialog("Restart the ground station service?", isPresented: $confirmStationRestart, titleVisibility: .visible) {
            Button("Restart station", role: .destructive) {
                Task { await session.perform("restart station service", "station", ["action": "restart"]) }
            }
        } message: {
            Text("The app reconnects when it's back (a few seconds). Recording continues in a new file.")
        }
    }

    private func perform(_ label: String, _ request: String, _ fields: [String: JSONValue] = [:]) {
        Task { await session.perform(label, "device", ["request": .string(request), "fields": .object(fields)]) }
    }
}

/// The station's position when it has no GPS fix (or to override the GPS):
/// type it, or take this phone's.
struct StationPositionView: View {
    let session: StationSession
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
                numberField("Latitude", "°", $lat)
                numberField("Longitude", "°", $lon)
                numberField("Altitude", "m MSL", $alt)
                Button {
                    Task { await usePhoneLocation() }
                } label: {
                    HStack {
                        Label("Use this phone's location", systemImage: "location")
                        if locator.busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(locator.busy)
            } footer: {
                Text("Stand next to the station when you take the phone's location. The station uses its position to work out where to point and to aim the tracker.")
            }
            Section {
                Button("Save to the station", action: save)
                    .disabled(!session.mayCommand || !loaded)
                if let message { Text(message).font(.footnote).foregroundStyle(.secondary) }
            }
        }
        .navigationTitle("Station position")
        .task { await load() }
    }

    private func numberField(_ label: String, _ unit: String, _ text: Binding<String>) -> some View {
        LabeledContent(label) {
            HStack(spacing: 4) {
                TextField(label, text: text)
                    .keyboardType(.numbersAndPunctuation)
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
        } catch {
            message = error.localizedDescription
        }
    }

    private func save() {
        guard let la = Double(lat), let lo = Double(lon), let al = Double(alt), abs(la) <= 90, abs(lo) <= 180 else {
            message = "Latitude, longitude and altitude must be numbers (latitude −90…90, longitude −180…180)."
            return
        }
        Task {
            let r = await session.perform("set station position", "settings", ["values": [
                "manual_position": .bool(manual), "station_lat": .double(la), "station_lon": .double(lo), "station_alt_m": .double(al)]])
            message = r == nil ? "Not saved - see the Control tab's log." : "Saved."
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
