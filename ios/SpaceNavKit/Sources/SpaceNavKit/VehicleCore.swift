// VehicleCore - the receive half of ground/spacenav_ground/core.py
// (StationCore): validates and decodes every received frame (docs/protocols.md
// 1.7), keeps per-vehicle link statistics (1.15) and de-duplicates events.
//
// It has no command half: through a ground station the station signs and
// retries commands itself. Keep this file in step with core.py - the
// parity test (Tests/.../ParityTests.swift) compares both on a recording.

import Foundation

/// Demodulation SNR limit per spreading factor (SX1276 datasheet).
public let snrLimitDB: [Int: Double] = [7: -7.5, 8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0]
public let profileSF: [Int: Int] = [Radio.Profile.FLIGHT.rawValue: 9, Radio.Profile.BEACON.rawValue: 11]

let recentSeqs = 64
/// Frames sent on the vehicle's fixed schedule (their spacing is the talk-window period).
let scheduledTypes: Set<Int> = [Radio.MSG_STATUS, Radio.MSG_FLIGHT, Radio.MSG_BEACON, Radio.MSG_SUMMARY]

public struct LinkStats: Sendable, Equatable {
    public var received = 0
    public var lost = 0
    public var duplicates = 0
    public var reboots = 0
    public var rejected: [String: Int] = [:]
    public var lastRssiDbm: Int?
    public var lastSnrDB: Double?
    public var lastMarginDB: Double?
    public var lastRxHostTime: Double?

    public var lossRatio: Double {
        let total = received + lost
        return total > 0 ? Double(lost) / Double(total) : 0
    }
}

/// One valid frame from a vehicle, decoded.
public struct Telemetry: Sendable {
    public var vehicleId: Int
    public var hostTime: Double
    public var header: Radio.FrameHeader
    public var typeName: String
    public var message: (any WirePayload)?   // nil for a type this version doesn't know
    public var rssiDbm: Int
    public var snrDB: Double
    public var freqErrorHz: Int
    public var profile: Int
    public var raw: Data
    public var duplicate = false        // same seq seen before (heard twice)
    public var repeatEvent = false      // an EVENT copy already reported
}

public struct VehicleState: Sendable {
    public let vehicleId: Int
    public var stats = LinkStats()
    public var boot: Int?
    public var lastSeq: Int?
    var recentSeqs: [Int] = []
    public var nonce: UInt32?
    public var lastStatus: Radio.StatusMsg?
    public var lastId: Radio.IdMsg?
    public var flightState: Int?
    var eventsSeen: Set<Int> = []       // boot << 8 | event_count
    public var unixTimeAtBoot: UInt32 = 0
    public var frameIntervalS: Double?
    var lastScheduledTime: Double?

    init(vehicleId: Int) { self.vehicleId = vehicleId }
}

public final class VehicleCore {
    public private(set) var vehicles: [Int: VehicleState] = [:]
    /// Frames not attributable to a vehicle, by validation step.
    public private(set) var rejected: [String: Int] = [:]
    public private(set) var modemProfile = Radio.Profile.FLIGHT.rawValue
    private var subscribers: [(Telemetry) -> Void] = []

    public init() {}

    public func subscribe(_ callback: @escaping (Telemetry) -> Void) { subscribers.append(callback) }

    /// Feeds one recorded / station record. True if it was an rx_frame.
    @discardableResult
    public func handle(record: Record) -> Bool {
        if let p = record.modemProfile { modemProfile = p }
        guard let evt = record.rxFrame else { return false }
        handleRxFrame(evt, hostTime: record.t)
        return true
    }

    private func reject(_ reason: String, vehicle: Int? = nil) {
        if let v = vehicle { vehicles[v]?.stats.rejected[reason, default: 0] += 1 }
        else { rejected[reason, default: 0] += 1 }
    }

    /// Validation steps of docs/protocols.md 1.7, then decode and account.
    @discardableResult
    public func handleRxFrame(_ evt: DeviceLink.RxFrameEvt, hostTime: Double) -> Telemetry? {
        guard DeviceLink.RxStatus(evt.status).contains(.LORA_CRC_OK) else { reject("lora_crc"); return nil }
        let frame: RadioFrame.Frame
        do { frame = try RadioFrame.parse(evt.frame) } catch { reject(error.rawValue); return nil }
        guard frame.direction == RadioFrame.dirDown else { reject("uplink"); return nil }

        let h = frame.header
        let id = Int(h.vehicleId)
        if vehicles[id] == nil { vehicles[id] = VehicleState(vehicleId: id) }
        let message: (any WirePayload)?
        do { message = try frame.message() } catch { reject("short_payload", vehicle: id); return nil }

        var vs = vehicles[id]!
        let duplicate = accountSeq(&vs, h)
        let snr = Double(evt.snrQ4) / 4.0
        vs.stats.lastRssiDbm = Int(evt.rssiDbm)
        vs.stats.lastSnrDB = snr
        vs.stats.lastMarginDB = profileSF[RadioFrame.flagsProfile(h.flags)].flatMap { sf in snrLimitDB[sf].map { snr - $0 } }
        vs.stats.lastRxHostTime = hostTime
        vs.flightState = Int(h.state)

        if scheduledTypes.contains(Int(h.type)) && !duplicate {
            if let last = vs.lastScheduledTime {
                let gap = hostTime - last
                if gap > 0.05 && gap < 60 {
                    vs.frameIntervalS = vs.frameIntervalS.map { 0.7 * $0 + 0.3 * gap } ?? gap
                }
            }
            vs.lastScheduledTime = hostTime
        }

        var repeatEvent = false
        switch message {
        case let m as Radio.StatusMsg:
            vs.lastStatus = m
            vs.nonce = m.sessionNonce
            if m.unixTimeAtBoot != 0 { vs.unixTimeAtBoot = m.unixTimeAtBoot }
        case let m as Radio.IdMsg:
            vs.lastId = m
            if m.unixTimeAtBoot != 0 { vs.unixTimeAtBoot = m.unixTimeAtBoot }
        case let m as Radio.EventMsg:
            let key = Int(h.boot) << 8 | Int(m.eventCount)
            repeatEvent = !vs.eventsSeen.insert(key).inserted
        default:
            break
        }
        vehicles[id] = vs

        let tel = Telemetry(
            vehicleId: id, hostTime: hostTime, header: h,
            typeName: Radio.messageNames[Int(h.type)] ?? String(format: "0x%02X", h.type),
            message: message, rssiDbm: Int(evt.rssiDbm), snrDB: snr, freqErrorHz: Int(evt.freqErrorHz),
            profile: Int(evt.profile), raw: frame.raw, duplicate: duplicate, repeatEvent: repeatEvent)
        for cb in subscribers { cb(tel) }
        return tel
    }

    /// Loss accounting from the sequence number (1.15). True for a duplicate.
    private func accountSeq(_ vs: inout VehicleState, _ h: Radio.FrameHeader) -> Bool {
        let boot = Int(h.boot), seq = Int(h.seq)
        if let b = vs.boot, b != boot {
            vs.stats.reboots += 1
            vs.lastSeq = nil
            vs.recentSeqs.removeAll()
            vs.eventsSeen.removeAll()
        }
        vs.boot = boot

        if vs.recentSeqs.contains(seq) {
            vs.stats.duplicates += 1
            return true
        }
        vs.recentSeqs.append(seq)
        if vs.recentSeqs.count > recentSeqs { vs.recentSeqs.removeFirst() }
        vs.stats.received += 1

        if let last = vs.lastSeq {
            let ahead = (seq - last) & 0xFFFF
            if ahead > 0 && ahead < 0x8000 {
                vs.stats.lost += ahead - 1
                vs.lastSeq = seq
            }
            // else: an older frame arriving late - received, not a gap
        } else {
            vs.lastSeq = seq
        }
        return false
    }

    /// How long one command attempt should wait for its ACK (mirrors core.py).
    public func attemptTimeout(for vehicleId: Int) -> Double {
        let interval = vehicles[vehicleId]?.frameIntervalS ?? 1.0
        return min(max(1.5 * interval + 0.8, 1.5), 15.0)
    }
}
