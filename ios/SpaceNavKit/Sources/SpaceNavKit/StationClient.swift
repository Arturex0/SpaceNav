// The client side of the ground station protocol - a port of
// ground/spacenav_ground/station/client.py. One WebSocket per connection,
// one JSON object per message, each with a "type" (protocol described in
// docs/ground-station-service.md#the-protocol).
//
// It hands records over exactly as the station recorded them; decoding is
// up to the caller (StationSession feeds them to a VehicleCore). A client
// is used for one connection: after it closes, make a new one and pass
// `since` to catch up.

import Foundation

public enum StationProtocol {
    public static let version = 1
    public static let defaultPort = 8765
    /// The station's own Wi-Fi address (SpaceNav-GS).
    public static let defaultAddress = "192.168.4.1"

    /// "spacenav-gs", "192.168.4.1:9000" or a full ws:// URL -> a ws:// URL.
    public static func url(for address: String) -> URL? {
        let a = address.trimmingCharacters(in: .whitespaces)
        if a.contains("://") { return URL(string: a) }
        guard !a.isEmpty else { return nil }
        let parts = a.split(separator: ":", omittingEmptySubsequences: false)
        if parts.count == 2 { return URL(string: "ws://\(parts[0]):\(parts[1].isEmpty ? "\(defaultPort)" : String(parts[1]))") }
        if parts.count > 2 { return URL(string: "ws://[\(a)]:\(defaultPort)") }     // bare IPv6
        return URL(string: "ws://\(a):\(defaultPort)")
    }
}

/// A refused or failed request. `kind` is the station's error kind
/// (not_allowed, no_modem, no_key, bad_request, timeout, failed), or
/// "connection" when the link to the station itself failed.
public struct StationError: Error, Equatable, CustomStringConvertible, Sendable {
    public var kind: String
    public var message: String
    public init(_ kind: String, _ message: String) {
        self.kind = kind
        self.message = message
    }
    public var description: String { message }

    public static let notAllowed = "not_allowed", noModem = "no_modem", noKey = "no_key"
    public static let badRequest = "bad_request", timeout = "timeout", failed = "failed"
    public static let connection = "connection"
}

/// What the station sends besides replies.
public enum StationEvent: Sendable {
    case records([Record])           // live records one at a time, history in chunks
    case historyDone
    case modem(JSONValue)
    case status(JSONValue)
    case trackerStatus(JSONValue)
    case other(JSONValue)
    case closed(String?)             // the connection ended (reason, if any); always the last event
}

public actor StationClient {
    public nonisolated let url: URL
    public nonisolated let events: AsyncStream<StationEvent>
    public private(set) var hello: JSONValue?
    public private(set) var lastRecordTime: Double?

    private let continuation: AsyncStream<StationEvent>.Continuation
    private let session: URLSession
    private var task: URLSessionWebSocketTask?
    private var reader: Task<Void, Never>?
    private var pending: [Int: CheckedContinuation<JSONValue, Error>] = [:]
    private var nextId = 1
    private var isClosed = false

    public init(url: URL) {
        self.url = url
        (events, continuation) = AsyncStream.makeStream(of: StationEvent.self, bufferingPolicy: .unbounded)
        let config = URLSessionConfiguration.ephemeral
        config.waitsForConnectivity = false
        session = URLSession(configuration: config)
    }

    public var mayCommand: Bool { hello?["may_command"]?.bool ?? false }
    public var stationHasKey: Bool { hello?["key"]?.bool ?? false }

    /// Connects, reads the hello, and subscribes to records newer than
    /// `since` (nil: all the station's history). Returns the hello.
    @discardableResult
    public func connect(since: Double? = nil, timeout: Double = 5) async throws -> JSONValue {
        let ws = session.webSocketTask(with: url)
        ws.maximumMessageSize = 1 << 22
        task = ws
        ws.resume()
        let hello: JSONValue
        do {
            hello = try await withTimeout(timeout, "no answer from the station at \(url.host ?? "?")") {
                try Self.decode(try await ws.receive())
            }
        } catch {
            ws.cancel(with: .goingAway, reason: nil)
            throw Self.connectionError(error)
        }
        guard hello["type"]?.string == "hello" else {
            ws.cancel(with: .goingAway, reason: nil)
            throw StationError(StationError.failed, "expected hello, got \(hello["type"]?.string ?? "?")")
        }
        guard hello["protocol"]?.int64 == Int64(StationProtocol.version) else {
            ws.cancel(with: .goingAway, reason: nil)
            throw StationError(StationError.failed, "the station speaks protocol \(hello["protocol"].map { "\($0)" } ?? "?"), this app \(StationProtocol.version)")
        }
        self.hello = hello
        try await send(["type": .string("subscribe"), "since": since.map { .double($0) } ?? .null])
        reader = Task { await self.readLoop(ws) }
        return hello
    }

    private func readLoop(_ ws: URLSessionWebSocketTask) async {
        var reason: String?
        do {
            while true {
                let msg = try Self.decode(try await ws.receive())
                switch msg["type"]?.string {
                case "record":
                    if let r = msg["record"].flatMap(Record.init(json:)) { deliver([r]) }
                case "history":
                    deliver((msg["records"]?.array ?? []).compactMap(Record.init(json:)))
                    if msg["final"]?.bool == true { continuation.yield(.historyDone) }
                case "reply":
                    if let id = msg["id"]?.int64, let c = pending.removeValue(forKey: Int(id)) { c.resume(returning: msg) }
                case "modem": continuation.yield(.modem(msg))
                case "status": continuation.yield(.status(msg))
                case "tracker_status": continuation.yield(.trackerStatus(msg))
                default: continuation.yield(.other(msg))
                }
            }
        } catch {
            if !isClosed { reason = Self.connectionError(error).message }
        }
        finish(reason)
    }

    private func deliver(_ records: [Record]) {
        guard !records.isEmpty else { return }
        lastRecordTime = records.last!.t
        continuation.yield(.records(records))
    }

    private func finish(_ reason: String?) {
        for c in pending.values { c.resume(throwing: StationError(StationError.connection, "lost the connection to the station")) }
        pending.removeAll()
        if !isClosed { isClosed = true }
        continuation.yield(.closed(reason))
        continuation.finish()
    }

    public func close() {
        isClosed = true
        task?.cancel(with: .normalClosure, reason: nil)
        if reader == nil { finish(nil) }
    }

    // ------------------------------------------------------------------ requests

    /// Sends a request and returns its `result`; throws StationError if the
    /// station refused or failed it, or didn't answer within `timeout`.
    public func request(_ type: String, _ fields: [String: JSONValue] = [:], timeout: Double = 10) async throws -> JSONValue {
        guard task != nil, !isClosed else { throw StationError(StationError.connection, "not connected to the station") }
        let id = nextId
        nextId += 1
        var msg = fields
        msg["type"] = .string(type)
        msg["id"] = .int(Int64(id))
        try await send(msg)
        let timer = Task {
            try await Task.sleep(for: .seconds(timeout))
            self.expire(id)
        }
        defer { timer.cancel() }
        let reply = try await withCheckedThrowingContinuation { pending[id] = $0 }
        guard reply["ok"]?.bool == true else {
            throw StationError(reply["kind"]?.string ?? StationError.failed, reply["error"]?.string ?? "failed")
        }
        return reply["result"] ?? .object([:])
    }

    private func expire(_ id: Int) {
        pending.removeValue(forKey: id)?.resume(throwing: StationError(StationError.timeout, "the station didn't answer in time"))
    }

    /// A vehicle command, e.g. command(vehicle: 1, words: ["locate", "on"]).
    /// The result has result, result_name, data (hex) and attempts.
    public func command(vehicle: Int, words: [String], timeout: Double = 120) async throws -> JSONValue {
        try await request("command", ["vehicle": .int(Int64(vehicle)), "words": .array(words.map { .string($0) })], timeout: timeout)
    }

    /// A modem request by name (get_status, reset_stats, set_profile, set_tx_power,
    /// set_auto_follow, reboot); returns the response's fields, or nil.
    public func device(_ request: String, _ fields: [String: JSONValue] = [:], timeout: Double = 10) async throws -> JSONValue? {
        let r = try await self.request("device", ["request": .string(request), "fields": .object(fields)], timeout: timeout)
        if case .null? = r["response"] { return nil }
        return r["response"]
    }

    @discardableResult
    public func setTime(_ unix: Double = Date().timeIntervalSince1970) async throws -> JSONValue {
        try await request("set_time", ["unix": .double(unix)])
    }

    // ------------------------------------------------------------------ plumbing

    private func send(_ msg: [String: JSONValue]) async throws {
        guard let ws = task else { throw StationError(StationError.connection, "not connected to the station") }
        let data = try JSONEncoder().encode(JSONValue.object(msg))
        do { try await ws.send(.string(String(decoding: data, as: UTF8.self))) }
        catch { throw Self.connectionError(error) }
    }

    private static func decode(_ message: URLSessionWebSocketTask.Message) throws -> JSONValue {
        let data: Data = switch message {
        case let .string(s): Data(s.utf8)
        case let .data(d): d
        @unknown default: Data()
        }
        return try JSONDecoder().decode(JSONValue.self, from: data)
    }

    private static func connectionError(_ error: Error) -> StationError {
        if let e = error as? StationError { return e }
        return StationError(StationError.connection, (error as NSError).localizedDescription)
    }

    private func withTimeout<T: Sendable>(_ seconds: Double, _ message: String,
                                          _ body: @escaping @Sendable () async throws -> T) async throws -> T {
        try await withThrowingTaskGroup(of: T.self) { group in
            group.addTask { try await body() }
            group.addTask {
                try await Task.sleep(for: .seconds(seconds))
                throw StationError(StationError.connection, message)
            }
            defer { group.cancelAll() }
            return try await group.next()!
        }
    }
}
