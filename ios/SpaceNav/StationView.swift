// The ground station itself: connection, modem, clock, GPS, recording,
// where to point. Mirrors the desktop Device panel's Ground station part.

import SwiftUI
import SpaceNavKit

struct StationView: View {
    let session: StationSession
    let vehicleId: Int?

    var body: some View {
        List {
            Section {
                NavigationLink { TrackerView(session: session, vehicleId: vehicleId) } label: {
                    TrackerSummary(tracker: session.trackerModel, north: session.trackerNorth)
                }
            }
            Section("Station") {
                Row("Name", [session.stationName, session.stationVersion.map { "v\($0)" }]
                    .compactMap { $0 }.joined(separator: " ").ifEmpty(Fmt.dash))
                Row("Address", session.address)
                Row("You may", session.mayCommand ? "watch and command" : "watch only", session.mayCommand ? nil : .orange)
                Row("Vehicle key", session.stationHasKey ? "installed" : "missing - commands won't work",
                    session.stationHasKey ? nil : .red)
                if let st = session.status {
                    Row("Clock", clockText(st["clock"]?.string), st["clock"]?.string == "unsynced" ? .red : nil)
                    Row("Recording", st["recording"]?.string ?? "not recording")
                    Row("Connected clients", st["clients"]?.int64.map { "\($0)" } ?? Fmt.dash)
                    Row("Up for", st["uptime_s"]?.double.map(Fmt.duration) ?? Fmt.dash)
                }
            }

            modemSection
            StationControlsSection(session: session)

            if let st = session.status {
                gpsSection(st)
                pointingSection(st)
            }

            if !session.notices.isEmpty {
                Section("Notices") {
                    ForEach(Array(session.notices.reversed().enumerated()), id: \.offset) { _, n in
                        Text(n).font(.footnote)
                    }
                }
            }
        }
        .navigationTitle("Station")
    }

    private func clockText(_ c: String?) -> String {
        switch c {
        case "ntp": "internet time (NTP)"
        case "gps": "from the station's GPS"
        case "client": "from a connected phone or laptop"
        case "unsynced": "not set - may be wrong"
        default: c ?? Fmt.dash
        }
    }

    @ViewBuilder
    private var modemSection: some View {
        Section("Modem") {
            if session.modemConnected {
                Row("Connected on", session.modem?["port"]?.string ?? "?")
                if let info = session.modem?["info"], info != .null {
                    let fw = info["fw_version"]?.int64 ?? 0
                    Row("Device", "\(Fmt.deviceTypeName(Int(info["device_type"]?.int64 ?? 0))), firmware \(fw)")
                }
                if let hb = session.heartbeat {
                    let f = hb.fields
                    Row("Radio", Fmt.radioStateName(Int(f["radio_state"]?.int64 ?? 0)))
                    Row("Profile", Fmt.profileName(Int(f["profile"]?.int64 ?? 0)))
                    Row("TX power", f["tx_power_dbm"]?.int64.map { "\($0) dBm" } ?? Fmt.dash)
                    Row("Received", "\(f["rx_packets"]?.int64 ?? 0) packets, \(f["rx_crc_errors"]?.int64 ?? 0) CRC errors")
                    Row("Sent", "\(f["tx_done"]?.int64 ?? 0) of \(f["tx_started"]?.int64 ?? 0), \(f["tx_timeouts"]?.int64 ?? 0) timeouts")
                }
            } else {
                Row("Modem", "not connected - plug it into the Pi", .red)
            }
            let bad = session.rejected.map { "\($0.key) \($0.value)" }.sorted().joined(separator: ", ")
            if !bad.isEmpty { Row("Frames rejected", bad) }
        }
    }

    private func gpsSection(_ st: JSONValue) -> some View {
        let g = st["gps"]
        let manual = st["position_source"]?.string == "manual"
        return Section("Station position") {
            if manual {
                Row("Source", "set by hand in the station settings")
            } else if g?["receiver"]?.bool != true {
                Row("GPS", "no GPS receiver")
            } else if g?["fix"]?.bool == true {
                Row("GPS", "fix, \(g?["satellites"]?.int64 ?? 0) satellites, HDOP \(Fmt.num(g?["hdop"]?.double, 2))")
                Row("Latitude", Fmt.num(g?["lat"]?.double, 6, "°"))
                Row("Longitude", Fmt.num(g?["lon"]?.double, 6, "°"))
                Row("Altitude", Fmt.num(g?["alt_m"]?.double, 1, "m"))
            } else {
                Row("GPS", "no fix yet", .orange)
            }
        }
    }

    @ViewBuilder
    private func pointingSection(_ st: JSONValue) -> some View {
        let all = st["pointing"]?.object ?? [:]
        let key = vehicleId.map(String.init) ?? all.keys.sorted().first
        if let key, let p = all[key] {
            Section("Point at vehicle \(key)") {
                Row("Azimuth", Fmt.num(p["azimuth_deg"]?.double, 1, "° true"))
                Row("Elevation", Fmt.num(p["elevation_deg"]?.double, 1, "°"))
                Row("Range", distance(p["range_m"]?.double))
                Row("Over the ground", distance(p["ground_m"]?.double))
                Row("Position age", Fmt.num(p["age_s"]?.double, 1, "s"))
            }
        }
    }

    private func distance(_ m: Double?) -> String {
        guard let m else { return Fmt.dash }
        return m >= 1000 ? String(format: "%.2f km", m / 1000) : String(format: "%.0f m", m)
    }
}


/// The tracker's state in one row, linking to the tracker screen.
struct TrackerSummary: View {
    let tracker: TrackerModel?
    let north: Double

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: "scope")
                .font(.title2.weight(.semibold))
                .foregroundStyle(.white)
                .frame(width: 44, height: 44)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(tint))
            VStack(alignment: .leading, spacing: 2) {
                Text("Antenna tracker").font(.headline)
                Text(detail).font(.subheadline).foregroundStyle(.secondary).lineLimit(2)
            }
        }
        .padding(.vertical, 4)
    }

    private var tint: Color {
        guard let t = tracker, t.connected else { return .gray }
        if t.hasFault { return .red }
        return t.follow != nil ? .blue : .accentColor
    }

    private var detail: String {
        guard let t = tracker, t.connected else { return "Not connected" }
        if t.hasFault { return "Fault: \(t.fault?.explanation ?? "?")" }
        var parts = [t.state?.name ?? "?"]
        if let f = t.follow { parts.append("following vehicle \(f)") }
        if let p = t.pointing(north: north) { parts.append(String(format: "%.0f° %@, %.0f° up", p.azimuth, Geo.compassPoint(p.azimuth), p.elevation.noNegativeZero)) }
        return parts.joined(separator: " · ")
    }
}
