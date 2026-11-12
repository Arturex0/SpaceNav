// Battery charge and time left, estimated from the voltage the vehicle
// reports - a port of ground/spacenav_ground/app/battery.py. Voltage sags
// under load and recovers at rest, so this is a guide, not a gauge.

import Foundation

public struct BatteryEstimate: Equatable, Sendable {
    public var volts: Double
    public var cells: Int
    public var cellV: Double
    public var plausible: Bool           // per-cell voltage in the LiPo range
    public var soc: Double?              // %
    public var remainingS: Double?       // nil: not enough data yet, or not discharging
    public var drainPctPerH: Double?

    public var summary: String {
        if !plausible {
            return String(format: "%.2f V (%.2f V per cell for %dS: not a LiPo pack - set the cell count, or it's on external power)",
                          volts, cellV, cells)
        }
        var text = String(format: "%.2f V, %dS LiPo ~%.0f %%", volts, cells, soc ?? 0)
        if let r = remainingS { text += ", ~\(Battery.formatDuration(r)) left" }
        else if drainPctPerH == nil { text += ", time left: measuring…" }
        else { text += ", not discharging" }
        return text
    }
}

public enum Battery {
    /// Resting voltage per cell -> % charge, typical LiPo.
    static let curve: [(Double, Double)] = [
        (4.20, 100), (4.15, 95), (4.11, 90), (4.08, 85), (4.02, 80), (3.98, 75), (3.95, 70), (3.91, 65),
        (3.87, 60), (3.85, 55), (3.84, 50), (3.82, 45), (3.80, 40), (3.79, 35), (3.77, 30), (3.75, 25),
        (3.73, 20), (3.71, 15), (3.69, 10), (3.61, 5), (3.27, 0)]
    static let cellMinV = 3.0, cellMaxV = 4.35
    static let windowS = 600.0, minSpanS = 120.0

    public static func socPercent(_ cellV: Double) -> Double {
        if cellV >= curve[0].0 { return 100 }
        for i in 0 ..< curve.count - 1 {
            let (vHi, pHi) = curve[i], (vLo, pLo) = curve[i + 1]
            if cellV >= vLo { return pLo + (cellV - vLo) / (vHi - vLo) * (pHi - pLo) }
        }
        return 0
    }

    public static func detectCells(_ maxV: Double) -> Int { max(1, Int((maxV / 4.25).rounded(.up))) }

    public static func formatDuration(_ seconds: Double) -> String {
        let minutes = Int((seconds / 60).rounded())
        if minutes >= 120 { return String(format: "%d h %02d min", minutes / 60, minutes % 60) }
        if minutes >= 60 { return String(format: "1 h %02d min", minutes - 60) }
        return "\(max(minutes, 1)) min"
    }

    /// From a voltage series (seconds, volts). `cells` nil: detect them.
    public static func estimate(times: [Double], volts: [Double], cells: Int? = nil) -> BatteryEstimate? {
        guard let v = volts.last, let maxV = volts.max(), let tEnd = times.last else { return nil }
        let n = cells ?? detectCells(maxV)
        let cellV = v / Double(n)
        guard cellV >= cellMinV && cellV <= cellMaxV else {
            return BatteryEstimate(volts: v, cells: n, cellV: cellV, plausible: false)
        }
        let soc = socPercent(cellV)
        // Least-squares slope of charge against time over the recent window.
        let pts = zip(times, volts).filter { $0.0 >= tEnd - windowS }.map { ($0.0, socPercent($0.1 / Double(n))) }
        var remaining: Double?, drain: Double?
        if pts.count >= 5, pts.last!.0 - pts.first!.0 >= minSpanS {
            let mt = pts.map(\.0).reduce(0, +) / Double(pts.count)
            let ms = pts.map(\.1).reduce(0, +) / Double(pts.count)
            let den = pts.map { ($0.0 - mt) * ($0.0 - mt) }.reduce(0, +)
            let slope = den != 0 ? pts.map { ($0.0 - mt) * ($0.1 - ms) }.reduce(0, +) / den : 0   // % per second
            drain = -slope * 3600
            if slope < -1e-6 { remaining = soc / -slope }
        }
        return BatteryEstimate(volts: v, cells: n, cellV: cellV, plausible: true, soc: soc,
                               remainingS: remaining, drainPctPerH: drain)
    }
}

extension BatteryEstimate {
    init(volts: Double, cells: Int, cellV: Double, plausible: Bool) {
        self.init(volts: volts, cells: cells, cellV: cellV, plausible: plausible, soc: nil, remainingS: nil, drainPctPerH: nil)
    }
}
