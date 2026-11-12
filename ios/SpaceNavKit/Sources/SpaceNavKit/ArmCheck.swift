// Pre-arm checks for the app's arm control. The flight computer makes the
// real decision (it refuses ARM_REQUEST unless it's in STANDBY with no
// critical fault, docs/protocols.md 1.11); these checks stop the phone from
// sending an arm that can't or shouldn't succeed, and say why.

import Foundation

public enum ArmCheck {
    /// The newest STATUS must be at most this old (seconds).
    public static let maxAgeS = 5.0

    /// Why arming is blocked right now; empty when it may go ahead.
    @MainActor
    public static func blockers(session: StationSession, vehicleId: Int?, now: Double = Date().timeIntervalSince1970) -> [String] {
        blockers(connected: session.connection == .connected, mayCommand: session.mayCommand,
                 stationHasKey: session.stationHasKey, modemConnected: session.modemConnected,
                 vehicle: vehicleId.flatMap { session.vehicles[$0] }, now: now)
    }

    public static func blockers(connected: Bool, mayCommand: Bool, stationHasKey: Bool, modemConnected: Bool,
                                vehicle: VehicleModel?, now: Double) -> [String] {
        guard connected else { return ["Not connected to the station."] }
        var out: [String] = []
        if !mayCommand { out.append("This phone may only watch: join the station's Wi-Fi (SpaceNav-GS).") }
        if !stationHasKey { out.append("The station has no vehicle key, so it can't sign commands.") }
        if !modemConnected { out.append("The station has no modem connected.") }
        guard let v = vehicle else { return out + ["No vehicle heard yet."] }

        if let state = v.state, state != Radio.FlightState.STANDBY.rawValue {
            out.append("The vehicle is in \(Fmt.stateName(state)), not STANDBY.")
        }
        guard let st = v.latest["status"], let status = st.message as? Radio.StatusMsg else {
            return out + ["No STATUS frame from the vehicle yet."]
        }
        let age = now - st.hostTime
        if age > maxAgeS {
            out.append(String(format: "Last STATUS was %.0f s ago (must be under %.0f s).", age, maxAgeS))
        }
        if !Radio.SysFlags(status.sysFlags).contains(.ARM_READY) {
            let critical = Radio.FaultBits(status.faults).intersection(Fmt.criticalFaults).names
            out.append(critical.isEmpty ? "The vehicle doesn't report arm-ready."
                       : "Not arm-ready: \(critical.joined(separator: ", ")) fault.")
        }
        return out
    }
}
