// Positions: the fix carried by a frame, distances and bearings, and the
// station's own position from its status.

import Foundation

/// A GPS fix from a STATUS, FLIGHT or BEACON frame (nil without a fix).
public struct PositionFix: Sendable, Equatable {
    public var lat: Double
    public var lon: Double
    public var alt: Double?
    public var fixType: Int
    public var satellites: Int

    public init?(_ msg: (any WirePayload)?) {
        let raw: (Int32, Int32, Int32, UInt8)
        switch msg {
        case let m as Radio.StatusMsg: raw = (m.lat, m.lon, m.gpsAlt, m.gpsFixSats)
        case let m as Radio.FlightMsg: raw = (m.lat, m.lon, m.gpsAlt, m.gpsFixSats)
        case let m as Radio.BeaconMsg: raw = (m.lat, m.lon, m.gpsAlt, m.gpsFixSats)
        default: return nil
        }
        guard let lat = Fmt.degrees(raw.0), let lon = Fmt.degrees(raw.1), raw.3 >> 5 != 0,
              abs(lat) <= 90, abs(lon) <= 180, !(lat == 0 && lon == 0) else { return nil }
        self.lat = lat
        self.lon = lon
        alt = Fmt.cmToM(raw.2)
        fixType = Int(raw.3 >> 5)
        satellites = Int(raw.3 & 0x1F)
    }
}

public enum Geo {
    static let earthRadius = 6_371_008.8     // mean radius, m

    /// Great-circle distance in metres (haversine; well under 0.5 % off at
    /// any range a rocket flies).
    public static func distance(lat1: Double, lon1: Double, lat2: Double, lon2: Double) -> Double {
        let p1 = lat1 * .pi / 180, p2 = lat2 * .pi / 180
        let dp = p2 - p1, dl = (lon2 - lon1) * .pi / 180
        let a = sin(dp / 2) * sin(dp / 2) + cos(p1) * cos(p2) * sin(dl / 2) * sin(dl / 2)
        return 2 * earthRadius * atan2(sqrt(a), sqrt(1 - a))
    }

    /// Initial bearing from point 1 to point 2, degrees clockwise from true north (0..<360).
    public static func bearing(lat1: Double, lon1: Double, lat2: Double, lon2: Double) -> Double {
        let p1 = lat1 * .pi / 180, p2 = lat2 * .pi / 180, dl = (lon2 - lon1) * .pi / 180
        let y = sin(dl) * cos(p2)
        let x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
        let deg = atan2(y, x) * 180 / .pi
        return (deg + 360).truncatingRemainder(dividingBy: 360)
    }

    /// "N", "NE", ... for a bearing.
    public static func compassPoint(_ bearing: Double) -> String {
        let names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
        return names[Int((bearing + 22.5).truncatingRemainder(dividingBy: 360) / 45) % 8]
    }

    /// "850 m" / "2.4 km".
    public static func formatDistance(_ m: Double) -> String {
        m >= 1000 ? String(format: "%.1f km", m / 1000) : String(format: "%.0f m", m)
    }
}

extension StationSession {
    /// The station's position: its manual position or its GPS fix, from the
    /// latest status (the station reports which it uses).
    public var stationPosition: (lat: Double, lon: Double)? {
        guard let g = status?["gps"], g["fix"]?.bool == true || status?["position_source"]?.string == "manual",
              let lat = g["lat"]?.double, let lon = g["lon"]?.double else { return nil }
        return (lat, lon)
    }
}

/// Reducing a long series to what a chart can show: per time bucket, the
/// minimum and the maximum (so peaks such as apogee survive), in time order.
public enum Decimate {
    public static func minMax(t: ArraySlice<Double>, v: ArraySlice<Double>, buckets: Int) -> [(t: Double, v: Double)] {
        let n = t.count
        guard n > 2 * buckets, buckets > 0, let t0 = t.first, let t1 = t.last, t1 > t0 else {
            return zip(t, v).map { ($0, $1) }
        }
        var out: [(t: Double, v: Double)] = []
        out.reserveCapacity(2 * buckets)
        let width = (t1 - t0) / Double(buckets)
        var i = t.startIndex
        let vOffset = v.startIndex - t.startIndex
        for b in 0 ..< buckets {
            let end = b == buckets - 1 ? t1 + 1 : t0 + Double(b + 1) * width
            var lo: (Double, Double)?, hi: (Double, Double)?
            while i < t.endIndex && t[i] < end {
                let p = (t[i], v[i + vOffset])
                if lo == nil || p.1 < lo!.1 { lo = p }
                if hi == nil || p.1 > hi!.1 { hi = p }
                i += 1
            }
            if let lo, let hi {
                if lo.0 <= hi.0 { out.append(lo); if hi != lo { out.append(hi) } }
                else { out.append(hi); out.append(lo) }
            }
        }
        return out
    }
}
