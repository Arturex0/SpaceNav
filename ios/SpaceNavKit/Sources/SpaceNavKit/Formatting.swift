// Turning protocol values into text for people - a port of
// ground/spacenav_ground/app/formatting.py. Unit conversions return nil for
// the protocol's "unknown" values.

import Foundation

public enum Fmt {
    public static let unknownI32 = Int32.min
    public static let unknownI16 = Int16.min
    public static let unknownI8 = Int8.min
    public static let dash = "—"

    /// Faults that block arming - mirrors CRITICAL_FAULT_MASK in common/core/health.c.
    public static let criticalFaults: Radio.FaultBits = [.IMU, .GPS, .FLASH_NOT_RESPONDING, .FLASH_ID_MISMATCH,
                                                         .LOG_SPACE_FULL, .RADIO, .BARO, .LOG]

    // ---------------------------------------------------------------- names

    public static func stateName(_ v: Int) -> String { Radio.FlightState(v).name ?? "#\(v)" }
    public static func eventName(_ v: Int) -> String { Radio.Event(v).name ?? "#\(v)" }
    public static func commandName(_ v: Int) -> String { Radio.Command(v).name ?? "#\(v)" }
    public static func ackResultName(_ v: Int) -> String { Radio.AckResult(v).name ?? "#\(v)" }
    public static func profileName(_ v: Int) -> String { Radio.Profile(v).name ?? "#\(v)" }
    public static func radioStateName(_ v: Int) -> String { DeviceLink.RadioState(v).name ?? "#\(v)" }
    public static func restModeName(_ v: Int) -> String { DeviceLink.RestMode(v).name ?? "#\(v)" }
    public static func deviceTypeName(_ v: Int) -> String { DeviceLink.DeviceType(v).name ?? "#\(v)" }

    public static func faultNames<T: BinaryInteger>(_ mask: T) -> [String] { Radio.FaultBits(mask).names }
    public static func hasCriticalFault<T: BinaryInteger>(_ mask: T) -> Bool {
        !Radio.FaultBits(mask).intersection(criticalFaults).isEmpty
    }

    public static func fixAndSats(_ b: UInt8) -> (fix: String, sats: Int) {
        let names = [0: "no fix", 1: "2D", 2: "3D", 3: "DGPS"]
        return (names[Int(b >> 5)] ?? "#\(b >> 5)", Int(b & 0x1F))
    }

    // ---------------------------------------------------------------- unit conversions

    public static func degrees(_ v: Int32) -> Double? { v == unknownI32 ? nil : Double(v) / 1e7 }
    public static func cmToM(_ v: Int32) -> Double? { v == unknownI32 ? nil : Double(v) / 100 }
    public static func dmsToMs(_ v: Int16) -> Double? { v == unknownI16 ? nil : Double(v) / 10 }
    public static func centiGToG(_ v: Int16) -> Double? { v == unknownI16 ? nil : Double(v) / 100 }
    public static func temperatureC(_ v: Int8) -> Int? { v == unknownI8 ? nil : Int(v) }
    public static func batteryV(_ mv: UInt16) -> Double? { mv == 0 ? nil : Double(mv) / 1000 }
    public static func gpsAgeS(_ v: UInt8) -> Double? { v == 255 ? nil : Double(v) / 100 }
    public static func tenthsS(_ v: UInt16) -> Double? { v == 0xFFFF ? nil : Double(v) / 10 }

    // ---------------------------------------------------------------- text

    /// A number with `digits` decimals and a unit, or a dash for unknown.
    public static func num(_ v: Double?, _ digits: Int = 1, _ unit: String = "") -> String {
        guard let v else { return dash }
        let s = String(format: "%.\(digits)f", v)
        return unit.isEmpty ? s : "\(s) \(unit)"
    }

    public static func num(_ v: Int?, _ unit: String = "") -> String {
        guard let v else { return dash }
        return unit.isEmpty ? "\(v)" : "\(v) \(unit)"
    }

    public static func age(_ seconds: Double?) -> String {
        guard let s = seconds else { return "never" }
        if s < 1 { return "just now" }
        if s < 120 { return String(format: "%.0f s ago", s) }
        return String(format: "%.0f min ago", s / 60)
    }

    public static func duration(_ seconds: Double) -> String {
        let s = Int(seconds.rounded())
        if s < 60 { return "\(s) s" }
        if s < 3600 { return "\(s / 60) min \(s % 60) s" }
        return "\(s / 3600) h \(s % 3600 / 60) min"
    }

    /// A one-line summary of a decoded radio message, for the frame log.
    public static func summary(_ msg: (any WirePayload)?) -> String {
        switch msg {
        case nil:
            return "(unknown message type)"
        case let m as Radio.StatusMsg:
            let (fix, sats) = fixAndSats(m.gpsFixSats)
            let faults = faultNames(m.faults).joined(separator: ",")
            return "faults \(faults.isEmpty ? "none" : faults), gps \(fix)/\(sats) sats, "
                + "temp \(num(temperatureC(m.temperature), "°C")), "
                + "log free \(m.logFreePct == 255 ? dash : "\(m.logFreePct)")%, battery \(num(batteryV(m.batteryMv), 2, "V"))"
        case let m as Radio.FlightMsg:
            let events = Radio.EventBits(m.events).names.joined(separator: ",")
            return "alt \(num(cmToM(m.gpsAlt), 1, "m")) (gps) / \(num(cmToM(m.baroAlt), 1, "m")) (baro), "
                + "accel \(num(centiGToG(m.accelAxial), 2, "g")), battery \(num(batteryV(m.batteryMv), 2, "V")), "
                + "events \(events.isEmpty ? "none" : events)"
        case let m as Radio.BeaconMsg:
            return "pos \(num(degrees(m.lat), 6)), \(num(degrees(m.lon), 6)), "
                + "landed \(m.timeSinceLanding) s ago, battery \(num(batteryV(m.batteryMv), 2, "V"))"
        case let m as Radio.SummaryMsg:
            return "apogee \(num(cmToM(m.apogee), 1, "m")), max accel \(num(centiGToG(m.maxAccel), 2, "g")), "
                + "t apogee \(num(tenthsS(m.tApogee), 1, "s"))"
        case let m as Radio.EventMsg:
            return "\(eventName(Int(m.event))) (#\(m.eventCount)) value \(m.value)"
        case let m as Radio.AckMsg:
            return "\(commandName(Int(m.command))) -> \(ackResultName(Int(m.result))) (cmd seq \(m.ackSeq))"
        case let m as Radio.IdMsg:
            return "callsign \(m.callsign.isEmpty ? dash : m.callsign), fw \(m.fwVersion >> 8).\(m.fwVersion & 0xFF)"
        case let m as Radio.TestMsg:
            return "test #\(m.testSeq), \(m.padding.count) B padding"
        case let m?:
            return String(describing: type(of: m))
        }
    }
}
