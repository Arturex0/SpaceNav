// The antenna tracker as the station reports it (its `tracker_status`
// messages and the tracker part of `hello` / `status`), and the conversion
// from mount angles to a sky direction. See docs/tracker.md and
// ground/spacenav_ground/station/tracker.py (mount_angles, snapshot).
//
// Mount angles: azimuth turns forever, clockwise; elevation ("tilt") is 0°
// straight up and ±90° the two horizons. Leaning to the negative side is
// "flipped": the antenna then looks over the top, 180° from the front.

import Foundation

public struct TrackerModel: Sendable, Equatable {
    public var connected: Bool
    public var port: String?
    public var state: DeviceLink.TrackerState?
    public var fault: DeviceLink.TrackerFault?
    public var flags: DeviceLink.TrackerFlags = []
    /// Mount angles and speeds, degrees and degrees per second.
    public var az: Double?
    public var el: Double?
    public var azTarget: Double?
    public var elTarget: Double?
    public var azSpeed: Double?
    public var elSpeed: Double?
    /// The vehicle being followed (nil: none).
    public var follow: Int?
    /// What following is doing or waiting for (empty when all is well).
    public var followNote: String
    /// Where following aims: true azimuth, elevation, range.
    public var aimAzimuth: Double?
    public var aimElevation: Double?
    public var aimRange: Double?

    /// From the station's tracker object (`tracker_status` or a snapshot).
    public init?(json: JSONValue?) {
        guard let j = json, j != .null else { return nil }
        connected = j["connected"]?.bool ?? false
        port = j["port"]?.string
        let s = j["status"]
        func deg(_ k: String) -> Double? { s?[k]?.double.map { $0 / 1000 } }
        state = s?["state"]?.int64.map { DeviceLink.TrackerState($0) }
        fault = s?["fault"]?.int64.map { DeviceLink.TrackerFault($0) }
        flags = DeviceLink.TrackerFlags(rawValue: Int(s?["flags"]?.int64 ?? 0))
        az = deg("az"); el = deg("el")
        azTarget = deg("az_target"); elTarget = deg("el_target")
        azSpeed = deg("az_speed"); elSpeed = deg("el_speed")
        let f = Int(j["follow"]?.int64 ?? 0)
        follow = f == 0 ? nil : f
        followNote = j["follow_note"]?.string ?? ""
        let aim = j["aim"]
        aimAzimuth = aim?["azimuth_deg"]?.double
        aimElevation = aim?["elevation_deg"]?.double
        aimRange = aim?["range_m"]?.double
    }

    public var moving: Bool { flags.contains(.AZ_MOVING) || flags.contains(.EL_MOVING) }
    public var enabled: Bool { flags.contains(.ENABLED) }
    public var homed: Bool { flags.contains(.EL_HOMED) }
    public var driversOK: Bool { flags.contains(.AZ_DRIVER_OK) && flags.contains(.EL_DRIVER_OK) }
    public var hasFault: Bool { (fault?.rawValue ?? 0) != 0 || state == .FAULT }

    /// Where the antenna points now, as a sky direction (true azimuth
    /// 0..<360, elevation above the horizon), given the north calibration.
    public func pointing(north: Double) -> (azimuth: Double, elevation: Double)? {
        guard let az, let el else { return nil }
        return Self.skyDirection(mountAz: az, tilt: el, north: north)
    }

    /// The inverse of the station's mount_angles().
    public static func skyDirection(mountAz: Double, tilt: Double, north: Double) -> (azimuth: Double, elevation: Double) {
        let flipped = tilt < 0
        let az = mountAz + north + (flipped ? 180 : 0)
        return (((az.truncatingRemainder(dividingBy: 360)) + 360).truncatingRemainder(dividingBy: 360), 90 - abs(tilt))
    }
}

extension DeviceLink.TrackerFault {
    /// What a fault means, for people.
    public var explanation: String {
        switch self {
        case .NONE: "none"
        case .DRIVER_UART: "the motor drivers don't answer (is the motor supply on?)"
        case .DRIVER_ERROR: "a motor driver reported an error (overheating, short, or open coil)"
        case .HOMING_FAILED: "homing didn't find the elevation switch"
        case .ESTOP: "emergency stop - enable the motors to clear it"
        default: description
        }
    }
}

extension StationSession {
    public var trackerModel: TrackerModel? { TrackerModel(json: tracker) }

    /// The station's north calibration (degrees), once settings are loaded.
    public var trackerNorth: Double { settings?["tracker_north_deg"]?.double ?? 0 }
}
