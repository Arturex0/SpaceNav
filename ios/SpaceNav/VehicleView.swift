// The vehicle dashboard: what the rocket last told us, decoded. Mirrors the
// desktop app's Vehicle panel (ground/spacenav_ground/app/panels/vehicle.py)
// plus its link-quality numbers.

import SwiftUI
import SpaceNavKit

struct VehicleView: View {
    let session: StationSession
    @Binding var vehicleId: Int?
    /// Switches to another tab (the map, the plots).
    var show: (AppTab) -> Void = { _ in }

    var body: some View {
        // Redraw every second so "last heard" ages count up between frames.
        TimelineView(.periodic(from: .now, by: 1)) { context in
            content(now: context.date.timeIntervalSince1970)
        }
        .navigationTitle(vehicleId.map { "Vehicle \($0)" } ?? "Vehicle")
        .onChange(of: session.vehicles.keys.sorted(), initial: true) { _, ids in
            if vehicleId == nil || !ids.contains(vehicleId!) { vehicleId = ids.first }
        }
    }

    @ViewBuilder
    private func content(now: Double) -> some View {
        if let id = vehicleId, let v = session.vehicles[id] {
            List {
                if session.vehicles.count > 1 {
                    Picker("Vehicle", selection: $vehicleId) {
                        ForEach(session.vehicles.keys.sorted(), id: \.self) { Text("Vehicle \($0)").tag(Int?.some($0)) }
                    }
                }
                header(v, now: now)
                position(v)
                flight(v)
                system(v)
                link(v)
                recovery(v)
                identity(v)
            }
        } else {
            ContentUnavailableView("No vehicle heard yet", systemImage: "dot.radiowaves.left.and.right",
                                   description: Text(session.modemConnected || session.hello == nil
                                                     ? "Waiting for a frame from the rocket."
                                                     : "The station has no modem connected."))
        }
    }

    private func header(_ v: VehicleModel, now: Double) -> some View {
        let age = v.lastHeard.map { max(0, now - $0) }
        let state = v.state.map(Fmt.stateName) ?? Fmt.dash
        return Section {
            VStack(alignment: .leading, spacing: 4) {
                Text(state)
                    .font(.system(size: 40, weight: .bold, design: .rounded))
                    .foregroundStyle(stateColor(v.state))
                // While catching up, the times are history being replayed: no alarm yet.
                let stale = (age ?? 0) > 10 && session.historyLoaded
                Text(session.historyLoaded ? "last heard \(Fmt.age(age))" : "catching up on history…")
                    .font(.subheadline.weight(stale ? .bold : .regular))
                    .foregroundStyle(stale ? .red : .secondary)
            }
            .padding(.vertical, 4)
        }
    }

    private func stateColor(_ s: Int?) -> Color {
        switch s {
        case Radio.FlightState.ARMED.rawValue: .orange
        case Radio.FlightState.ASCENT.rawValue, Radio.FlightState.DESCENT.rawValue: .red
        case Radio.FlightState.RECOVERY.rawValue: .green
        default: .primary
        }
    }

    @ViewBuilder
    private func position(_ v: VehicleModel) -> some View {
        if let t = v.latest(of: "status", "flight", "beacon") {
            let p = PositionFields(t.message)
            Section("Position (GPS)") {
                Row("Latitude", Fmt.num(p.lat, 6, "°"))
                Row("Longitude", Fmt.num(p.lon, 6, "°"))
                Row("Altitude", Fmt.num(p.alt, 1, "m MSL")
                    + (p.alt.flatMap { a in v.padGpsAltM.map { String(format: ", %.1f m above pad", a - $0) } } ?? ""))
                if v.padGpsAltM != nil || v.padPressurePa != nil {
                    Row("Pad", [v.padGpsAltM.map { String(format: "%.1f m MSL (GPS average)", $0) },
                                v.padPressurePa.map { String(format: "%.2f hPa", Double($0) / 100) }]
                        .compactMap { $0 }.joined(separator: ", "))
                }
                let (fix, sats) = Fmt.fixAndSats(p.fixSats)
                Row("Fix", "\(fix), \(sats) satellites", fix == "no fix" ? .red : nil)
                if let m = t.message as? Radio.FlightMsg {
                    Row("Fix age", Fmt.num(Fmt.gpsAgeS(m.gpsAge), 2, "s"))
                }
                if v.position != nil {
                    ActionRow(title: "Show on the map", icon: "map") { show(.map) }
                }
            }
        }
    }

    @ViewBuilder
    private func flight(_ v: VehicleModel) -> some View {
        if let m = v.latest["flight"]?.message as? Radio.FlightMsg {
            Section("Flight") {
                Row("Baro altitude", Fmt.num(Fmt.cmToM(m.baroAlt), 1, "m above pad")
                    + (v.baroAboveSea(m.baroAlt).map { String(format: ", %.1f m MSL", $0) } ?? ""))
                Row("Vertical speed", Fmt.num(Fmt.dmsToMs(m.velZ), 1, "m/s"))
                Row("Axial accel", Fmt.num(Fmt.centiGToG(m.accelAxial), 2, "g"))
                Row("Events", Radio.EventBits(m.events).names.joined(separator: ", ").ifEmpty("none"))
            }
        }
    }

    @ViewBuilder
    private func system(_ v: VehicleModel) -> some View {
        Section("System") {
            if let e = v.batteryEstimate {
                let color: Color? = e.plausible && e.soc != nil ? (e.soc! < 20 ? .red : e.soc! < 40 ? .orange : nil) : nil
                Row("Battery", e.summary, color)
            }
            if let st = v.latest["status"], let m = st.message as? Radio.StatusMsg {
                faultsRow(m.faults)
                Row("Temperature", Fmt.num(Fmt.temperatureC(m.temperature), "°C"))
                Row("Log free", m.logFreePct == 255 ? Fmt.dash : "\(m.logFreePct) %",
                    m.logFreePct != 255 && m.logFreePct < 10 ? .orange : nil)
                Row("Flags", Radio.SysFlags(m.sysFlags).names.joined(separator: ", ").ifEmpty("none"))
                Row("Uplink heard", m.uplinkRssi == Fmt.unknownI16 ? "never"
                    : String(format: "%d dBm, SNR %.1f dB", m.uplinkRssi, Double(m.uplinkSnrQ4) / 4))
                Row("GPS time", m.unixTimeAtBoot == 0 ? "no GPS time yet"
                    : Date(timeIntervalSince1970: Double(m.unixTimeAtBoot) + Double(st.header.timeMs) / 1000)
                        .formatted(date: .abbreviated, time: .standard))
            } else if let m = v.latest(of: "flight", "beacon")?.message {
                if let f = m as? Radio.FlightMsg { faultsRow(UInt32(f.faults)) }
                if let b = m as? Radio.BeaconMsg { faultsRow(UInt32(b.faults)) }
            }
        }
    }

    private func faultsRow(_ mask: UInt32) -> some View {
        let names = Fmt.faultNames(mask)
        return Row("Faults", names.joined(separator: ", ").ifEmpty("none"),
                   Fmt.hasCriticalFault(mask) ? .red : names.isEmpty ? .green : .orange)
    }

    private func link(_ v: VehicleModel) -> some View {
        let s = v.stats
        return Section("Link") {
            Row("Signal", s.lastRssiDbm.map { "\($0) dBm" } ?? Fmt.dash)
            Row("SNR", Fmt.num(s.lastSnrDB, 1, "dB"))
            Row("Margin", Fmt.num(s.lastMarginDB, 1, "dB"), (s.lastMarginDB ?? 99) < 3 ? .orange : nil)
            Row("Lost", String(format: "%.1f %% (%d of %d)", s.lossRatio * 100, s.lost, s.received + s.lost),
                s.lossRatio > 0.2 ? .orange : nil)
            Row("Duplicates", "\(s.duplicates)")
            if s.reboots > 0 { Row("Reboots seen", "\(s.reboots)", .orange) }
            NavigationLink { LogView(session: session) } label: {
                Label("Frames and events", systemImage: "list.bullet.rectangle")
            }
        }
    }

    @ViewBuilder
    private func recovery(_ v: VehicleModel) -> some View {
        let beacon = v.latest["beacon"]?.message as? Radio.BeaconMsg
        let summary = v.latest["summary"]?.message as? Radio.SummaryMsg
        if beacon != nil || summary != nil {
            Section("Recovery") {
                if let b = beacon { Row("Landed", "\(b.timeSinceLanding) s before the last beacon") }
                if let m = summary {
                    Row("Apogee", Fmt.num(Fmt.cmToM(m.apogee), 1, "m above pad"))
                    Row("Max accel", Fmt.num(Fmt.centiGToG(m.maxAccel), 2, "g"))
                    Row("Time to apogee", Fmt.num(Fmt.tenthsS(m.tApogee), 1, "s"))
                    Row("Flight time", Fmt.num(Fmt.tenthsS(m.tLanding), 1, "s"))
                }
            }
        }
    }

    @ViewBuilder
    private func identity(_ v: VehicleModel) -> some View {
        Section("Identity") {
            if let m = v.latest["id"]?.message as? Radio.IdMsg {
                Row("Callsign", m.callsign.ifEmpty(Fmt.dash))
                Row("Firmware", "\(m.fwVersion >> 8).\(m.fwVersion & 0xFF)")
            }
            if let t = v.latest(of: "status", "flight", "beacon", "summary", "event", "ack", "id") {
                Row("Radio profile", Fmt.profileName(RadioFrame.flagsProfile(t.header.flags)))
            }
        }
    }
}

/// Position fields shared by STATUS, FLIGHT and BEACON.
struct PositionFields {
    var lat: Double?, lon: Double?, alt: Double?, fixSats: UInt8 = 0

    init(_ msg: (any WirePayload)?) {
        switch msg {
        case let m as Radio.StatusMsg: self.init(m.lat, m.lon, m.gpsAlt, m.gpsFixSats)
        case let m as Radio.FlightMsg: self.init(m.lat, m.lon, m.gpsAlt, m.gpsFixSats)
        case let m as Radio.BeaconMsg: self.init(m.lat, m.lon, m.gpsAlt, m.gpsFixSats)
        default: self.init(Fmt.unknownI32, Fmt.unknownI32, Fmt.unknownI32, 0)
        }
    }

    private init(_ lat: Int32, _ lon: Int32, _ alt: Int32, _ fs: UInt8) {
        self.lat = Fmt.degrees(lat)
        self.lon = Fmt.degrees(lon)
        self.alt = Fmt.cmToM(alt)
        fixSats = fs
    }
}

/// One label / value line.
struct Row: View {
    let label: String
    let value: String
    let color: Color?

    init(_ label: String, _ value: String, _ color: Color? = nil) {
        self.label = label
        self.value = value
        self.color = color
    }

    var body: some View {
        LabeledContent(label) {
            Text(value)
                .foregroundStyle(color ?? .secondary)
                .multilineTextAlignment(.trailing)
                .textSelection(.enabled)
        }
    }
}

extension String {
    func ifEmpty(_ fallback: String) -> String { isEmpty ? fallback : self }
}
