// A ground station session - what the app shows, kept up to date. A port of
// StationSession in ground/spacenav_ground/app/sessions.py: the station's
// records feed a local VehicleCore exactly like a replay, commands go to the
// station (which signs and sends them), and after a dropout it keeps
// retrying, then catches up on what it missed (`since`).

import Foundation
import Observation

/// A time series for display (plots, battery estimate), capped in length.
public struct Series: Sendable, Equatable {
    public var t: [Double] = []
    public var v: [Double] = []
    public static let maxPoints = 20_000
    /// Trimmed in batches of this many, so adding a point stays O(1).
    static let slack = 2_000

    public init() {}

    mutating func add(_ time: Double, _ value: Double?) {
        guard let value, value.isFinite else { return }
        t.append(time)
        v.append(value)
        if t.count > Self.maxPoints + Self.slack {
            t.removeFirst(t.count - Self.maxPoints)
            v.removeFirst(v.count - Self.maxPoints)
        }
    }

    public var isEmpty: Bool { v.isEmpty }
}

/// One GPS position of a vehicle.
public struct TrackPoint: Sendable, Equatable {
    public var t: Double
    public var lat: Double
    public var lon: Double
    public var alt: Double?
}

/// Everything known about one vehicle, for the screens.
public struct VehicleModel: Sendable {
    public let id: Int
    /// The latest frame of each type, by type name ("status", "flight", ...).
    public var latest: [String: Telemetry] = [:]
    public var lastHeard: Double?
    public var state: Int?
    public var stats = LinkStats()
    /// "battery" (V), "gps_alt", "baro_alt", "gps_agl", "baro_msl" (m), "rssi" (dBm), "snr",
    /// "margin" (dB), "vel_z" (m/s), "accel" (g), "temperature" (°C). The vehicle sends GPS above sea
    /// level and the barometer above the pad; gps_agl / baro_msl are the other frame of each, from the
    /// pad's GPS height in STATUS (radio 1.2) - none until one arrives.
    public var series: [String: Series] = [:]
    /// The pad's averaged GPS altitude (m MSL) and reference pressure (Pa), from the latest STATUS.
    public var padGpsAltM: Double?
    public var padPressurePa: Int?

    /// GPS altitude above the pad, m.
    public func gpsAbovePad(_ gpsAltCm: Int32) -> Double? {
        guard let a = Fmt.cmToM(gpsAltCm), let pad = padGpsAltM else { return nil }
        return a - pad
    }

    /// Barometric altitude above sea level (pad GPS height + baro above pad), m.
    public func baroAboveSea(_ baroAltCm: Int32) -> Double? {
        guard let a = Fmt.cmToM(baroAltCm), let pad = padGpsAltM else { return nil }
        return pad + a
    }
    /// GPS positions with a fix, oldest first.
    public var track: [TrackPoint] = []
    public static let maxTrack = 20_000

    /// The newest position with a fix.
    public var position: TrackPoint? { track.last }

    /// The newest of the given frame types.
    public func latest(of types: String...) -> Telemetry? {
        types.compactMap { latest[$0] }.max { $0.hostTime < $1.hostTime }
    }

    public var batteryEstimate: BatteryEstimate? {
        guard let s = series["battery"], !s.v.isEmpty else { return nil }
        return Battery.estimate(times: s.t, volts: s.v)
    }
}

public struct EventRow: Sendable, Identifiable {
    public let id: Int
    public let t: Double
    public let vehicle: Int
    public let name: String
    public let text: String
}

public struct FrameRow: Sendable, Identifiable {
    public let id: Int
    public let t: Double
    public let vehicle: Int
    public let type: String
    public let seq: Int
    public let rssi: Int
    public let snr: Double
    public let duplicate: Bool
    public let summary: String
}

/// One line in the command log: something this phone asked for, and how it went.
public struct CommandLogEntry: Sendable, Identifiable {
    public let id: Int
    public let t: Double
    public let what: String
    public var outcome: String?          // nil while waiting for the answer
    public var ok: Bool?
    /// The vehicle's answer, for a command.
    public var result: CommandResult?
    /// The station's reply, for any other request that succeeded.
    public var reply: JSONValue?
}

public struct CommandResult: Sendable {
    public var result: Int
    public var resultName: String
    public var data: Data
    public var attempts: Int
    public var ok: Bool { result == Radio.AckResult.OK.rawValue }
}

@MainActor @Observable
public final class StationSession {
    public enum Connection: Equatable, Sendable {
        case connecting
        case connected
        case reconnecting(String)
        case failed(String)
        case closed
    }

    public let address: String
    public private(set) var connection: Connection = .connecting
    public private(set) var hello: JSONValue?
    /// The station's once-a-second `status` message.
    public private(set) var status: JSONValue?
    /// The tracker: hello's snapshot, then `tracker_status` messages.
    @ObservationIgnored public private(set) var tracker: JSONValue?
    /// The tracker, parsed; changes only when something shown changes (the
    /// station sends its status 10 times a second, mostly identical).
    public private(set) var trackerModel: TrackerModel?

    private func setTracker(_ json: JSONValue) {
        tracker = json
        let model = TrackerModel(json: json)
        if model != trackerModel { trackerModel = model }
    }
    /// The station's modem: connected, port, info (GET_INFO fields).
    public private(set) var modem: JSONValue?
    /// The station settings (tracker calibration, follow, manual position), once read.
    public private(set) var settings: JSONValue?
    /// The modem's latest heartbeat record (radio state, counters).
    public private(set) var heartbeat: Record?
    public private(set) var vehicles: [Int: VehicleModel] = [:]
    public private(set) var events: [EventRow] = []
    public private(set) var frames: [FrameRow] = []
    /// Frames not attributable to a vehicle, by reason.
    public private(set) var rejected: [String: Int] = [:]
    public private(set) var notices: [String] = []
    public private(set) var historyLoaded = false
    /// Records received since connecting (shown while catching up).
    public private(set) var recordsReceived = 0
    /// What this phone asked for (commands, modem and station requests), newest last.
    public private(set) var commandLog: [CommandLogEntry] = []
    public private(set) var lastRecordTime: Double?

    public static let maxFrames = 500
    public static let maxEvents = 500

    private let core = VehicleCore()
    private var client: StationClient?
    private var runner: Task<Void, Never>?
    private var stopping = false
    private var rowId = 0

    public init(address: String) {
        self.address = address
    }

    public var mayCommand: Bool { hello?["may_command"]?.bool ?? false }
    public var stationHasKey: Bool { hello?["key"]?.bool ?? false }
    public var stationName: String? { hello?["station"]?["name"]?.string }
    public var stationVersion: String? { hello?["station"]?["version"]?.string }
    public var modemConnected: Bool { modem?["connected"]?.bool ?? false }

    // ------------------------------------------------------------------ lifecycle

    public func start() {
        guard runner == nil else { return }
        stopping = false
        runner = Task { await run() }
    }

    public func stop() {
        stopping = true
        runner?.cancel()
        runner = nil
        let c = client
        client = nil
        connection = .closed
        Task { await c?.close() }
    }

    private func run() async {
        var everConnected = false
        while !stopping {
            guard let url = StationProtocol.url(for: address) else {
                connection = .failed("“\(address)” isn't a station address")
                return
            }
            let c = StationClient(url: url)
            do {
                let h = try await c.connect(since: lastRecordTime)
                if stopping { await c.close(); return }
                client = c
                historyLoaded = false
                recordsReceived = 0
                apply(hello: h)
                connection = .connected
                if everConnected { notice("reconnected - caught up on what was missed") }
                everConnected = true
                if mayCommand { _ = try? await c.setTime() }    // the Pi has no clock battery
                var reason: String?
                for await event in c.events {
                    if case let .closed(r) = event { reason = r } else { handle(event) }
                    // History arrives faster than it's processed: let the
                    // screen draw between chunks, so it fills in progressively.
                    if case .records = event { await Task.yield() }
                }
                client = nil
                if stopping { return }
                let text = reason ?? "the station closed the connection"
                connection = .reconnecting(text)
                notice("lost the connection to the station (\(text)) - reconnecting")
            } catch {
                if stopping { return }
                let text = (error as? StationError)?.message ?? error.localizedDescription
                if !everConnected {
                    connection = .failed(text)
                    runner = nil
                    return
                }
                connection = .reconnecting(text)
            }
            try? await Task.sleep(for: .seconds(2))
        }
    }

    private func apply(hello h: JSONValue) {
        hello = h
        modem = h["modem"]
        if let t = h["tracker"], t != .null { setTracker(t) }
    }

    private func notice(_ text: String) {
        notices.append(text)
        if notices.count > 50 { notices.removeFirst() }
    }

    // ------------------------------------------------------------------ incoming

    func handle(_ event: StationEvent) {
        switch event {
        case let .records(rs):
            recordsReceived += rs.count
            ingest(rs)
        case .historyDone: historyLoaded = true
        case let .status(s): status = s
        case let .trackerStatus(t): setTracker(t)
        case let .modem(m):
            modem = m
            let connected = m["connected"]?.bool ?? false
            notice(connected ? "the station's modem connected on \(m["port"]?.string ?? "?")" : "the station's modem disconnected")
        case .other, .closed: break
        }
    }

    /// Feeds records to the core and updates the model in one go (history
    /// arrives in chunks of hundreds). Everything is mutated in place, so a
    /// chunk costs time proportional to its size, not to what's stored.
    func ingest(_ records: [Record]) {
        var vs = vehicles
        var evs = events
        var newFrames: [(Int, Telemetry)] = []
        var hb: Record?
        for r in records {
            lastRecordTime = r.t
            if r.event == "heartbeat" { hb = r }
            if r.modemProfile != nil || r.event != "rx_frame" { core.handle(record: r); continue }
            guard let evt = r.rxFrame, let tel = core.handleRxFrame(evt, hostTime: r.t) else { continue }
            update(&vs, with: tel)
            rowId += 1
            newFrames.append((rowId, tel))
            if newFrames.count > 2 * Self.maxFrames { newFrames.removeFirst(newFrames.count - Self.maxFrames) }
            if let e = tel.message as? Radio.EventMsg, !tel.repeatEvent {
                evs.append(EventRow(id: rowId, t: tel.hostTime, vehicle: tel.vehicleId,
                                    name: Fmt.eventName(Int(e.event)), text: Fmt.summary(e)))
            }
        }
        // Only the frames that stay in the log get their text made.
        var frs = frames
        frs.append(contentsOf: newFrames.suffix(Self.maxFrames).map { id, tel in
            FrameRow(id: id, t: tel.hostTime, vehicle: tel.vehicleId, type: tel.typeName,
                     seq: Int(tel.header.seq), rssi: tel.rssiDbm, snr: tel.snrDB,
                     duplicate: tel.duplicate, summary: Fmt.summary(tel.message))
        })
        if frs.count > Self.maxFrames { frs.removeFirst(frs.count - Self.maxFrames) }
        if evs.count > Self.maxEvents { evs.removeFirst(evs.count - Self.maxEvents) }
        for (id, state) in core.vehicles { vs[id]?.stats = state.stats }
        vehicles = vs
        frames = frs
        events = evs
        rejected = core.rejected
        if let hb { heartbeat = hb }
    }

    private func update(_ vs: inout [Int: VehicleModel], with tel: Telemetry) {
        let id = tel.vehicleId
        if vs[id] == nil { vs[id] = VehicleModel(id: id) }
        // Mutating through the dictionary subscript keeps the arrays uniquely
        // referenced: appending doesn't copy them.
        func add(_ name: String, _ value: Double?) {
            vs[id]!.series[name, default: Series()].add(tel.hostTime, value)
        }
        if !tel.duplicate { vs[id]!.latest[tel.typeName] = tel }
        vs[id]!.lastHeard = tel.hostTime
        vs[id]!.state = Int(tel.header.state)
        add("rssi", Double(tel.rssiDbm))
        add("snr", tel.snrDB)
        add("margin", core.vehicles[id]?.stats.lastMarginDB)
        guard !tel.duplicate else { return }
        let pos = PositionFix(tel.message)
        switch tel.message {
        case let m as Radio.StatusMsg:
            vs[id]!.padGpsAltM = Fmt.cmToM(m.padGpsAlt)
            vs[id]!.padPressurePa = m.padPressure == 0 ? nil : Int(m.padPressure)
            add("battery", Fmt.batteryV(m.batteryMv))
            add("gps_alt", Fmt.cmToM(m.gpsAlt))
            add("gps_agl", vs[id]!.gpsAbovePad(m.gpsAlt))
            add("baro_alt", Fmt.cmToM(m.baroAlt))
            add("baro_msl", vs[id]!.baroAboveSea(m.baroAlt))
            add("temperature", Fmt.temperatureC(m.temperature).map(Double.init))
        case let m as Radio.FlightMsg:
            add("battery", Fmt.batteryV(m.batteryMv))
            add("gps_alt", Fmt.cmToM(m.gpsAlt))
            add("gps_agl", vs[id]!.gpsAbovePad(m.gpsAlt))
            add("baro_alt", Fmt.cmToM(m.baroAlt))
            add("baro_msl", vs[id]!.baroAboveSea(m.baroAlt))
            add("vel_z", Fmt.dmsToMs(m.velZ))
            add("accel", Fmt.centiGToG(m.accelAxial))
        case let m as Radio.BeaconMsg:
            add("battery", Fmt.batteryV(m.batteryMv))
            add("gps_alt", Fmt.cmToM(m.gpsAlt))
            add("gps_agl", vs[id]!.gpsAbovePad(m.gpsAlt))
        default:
            break
        }
        if let pos {
            vs[id]!.track.append(TrackPoint(t: tel.hostTime, lat: pos.lat, lon: pos.lon, alt: pos.alt))
            if vs[id]!.track.count > VehicleModel.maxTrack + Series.slack {
                vs[id]!.track.removeFirst(vs[id]!.track.count - VehicleModel.maxTrack)
            }
        }
    }

    // ------------------------------------------------------------------ requests

    private func connectedClient() throws -> StationClient {
        guard let c = client else { throw StationError(StationError.connection, "not connected to the station") }
        return c
    }

    /// Sends a vehicle command through the station (same words as `spacenav command`).
    public func command(vehicle: Int, words: [String]) async throws -> CommandResult {
        let r = try await connectedClient().command(vehicle: vehicle, words: words)
        let result = Int(r["result"]?.int64 ?? -1)
        return CommandResult(result: result, resultName: r["result_name"]?.string ?? Fmt.ackResultName(result),
                             data: r["data"]?.string.flatMap { Data(hexString: $0) } ?? Data(),
                             attempts: Int(r["attempts"]?.int64 ?? 0))
    }

    /// Sends a vehicle command and records it and its answer in `commandLog`.
    /// Returns the finished log entry: `ok` is true only for an OK answer.
    @discardableResult
    public func run(vehicle: Int, words: [String]) async -> CommandLogEntry {
        let id = logStart("vehicle \(vehicle): \(words.joined(separator: " "))")
        do {
            let r = try await command(vehicle: vehicle, words: words)
            let tries = r.attempts == 1 ? "1 attempt" : "\(r.attempts) attempts"
            return logEnd(id, "\(r.resultName) (\(tries))" + (r.data.isEmpty ? "" : ", data \(r.data.hexString)"), r.ok) {
                $0.result = r
            }
        } catch {
            return logEnd(id, Self.describe(error), false)
        }
    }

    /// Any other request (device, settings, station, tracker), logged under `label`.
    @discardableResult
    public func perform(_ label: String, _ type: String, _ fields: [String: JSONValue] = [:]) async -> CommandLogEntry {
        let id = logStart(label)
        do {
            let r = try await request(type, fields)
            absorb(type, r)
            return logEnd(id, "done", true) { $0.reply = r }
        } catch {
            return logEnd(id, Self.describe(error), false)
        }
    }

    /// Reads the station settings into `settings`.
    public func refreshSettings() async {
        if let r = try? await request("settings", ["values": .null]) { absorb("settings", r) }
    }

    /// Keeps what a reply tells us about the settings. (A tracker reply's
    /// snapshot is taken before the tracker reports its new state, so the
    /// tracker is only taken from the live tracker_status stream.)
    private func absorb(_ type: String, _ reply: JSONValue) {
        if type == "settings", let s = reply["settings"] { settings = s }
        if type == "tracker", reply["config"] == nil, reply["connected"] != nil, tracker == nil { setTracker(reply) }
    }

    /// A line in the command log for something the app itself refused to send.
    public func noteLocally(_ text: String) {
        logEnd(logStart(text), "not sent", false)
    }

    public static func describe(_ error: Error) -> String {
        guard let e = error as? StationError else { return error.localizedDescription }
        switch e.kind {
        case StationError.notAllowed: return "refused: this phone may only watch (join SpaceNav-GS)"
        case StationError.timeout: return "no answer from the vehicle - \(e.message)"
        default: return e.message
        }
    }

    private func logStart(_ what: String) -> Int {
        rowId += 1
        commandLog.append(CommandLogEntry(id: rowId, t: Date().timeIntervalSince1970, what: what))
        if commandLog.count > 200 { commandLog.removeFirst() }
        return rowId
    }

    @discardableResult
    private func logEnd(_ id: Int, _ outcome: String, _ ok: Bool,
                        _ extra: (inout CommandLogEntry) -> Void = { _ in }) -> CommandLogEntry {
        guard let i = commandLog.lastIndex(where: { $0.id == id }) else {
            var e = CommandLogEntry(id: id, t: Date().timeIntervalSince1970, what: "", outcome: outcome, ok: ok)
            extra(&e)
            return e
        }
        commandLog[i].outcome = outcome
        commandLog[i].ok = ok
        extra(&commandLog[i])
        return commandLog[i]
    }

    public func device(_ request: String, _ fields: [String: JSONValue] = [:]) async throws -> JSONValue? {
        try await connectedClient().device(request, fields)
    }

    public func request(_ type: String, _ fields: [String: JSONValue] = [:], timeout: Double = 10) async throws -> JSONValue {
        try await connectedClient().request(type, fields, timeout: timeout)
    }
}
