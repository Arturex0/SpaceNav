// Recordings and station records - ground/spacenav_ground/rawlog.py.
//
// One JSON object per line (or per station `record` message). Every record
// has "t" (host UNIX time) and "event" (the device link event name); the
// event's fields follow under their schema names, byte fields as hex.
// An "rx_frame" keeps the radio frame exactly as received.

import Foundation

/// Any JSON value, keeping 64-bit integers exact (JSONSerialization would
/// turn large ones into Double).
public enum JSONValue: Codable, Equatable, Sendable {
    case null
    case bool(Bool)
    case int(Int64)
    case uint(UInt64)
    case double(Double)
    case string(String)
    case array([JSONValue])
    case object([String: JSONValue])

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Int64.self) { self = .int(v) }
        else if let v = try? c.decode(UInt64.self) { self = .uint(v) }
        else if let v = try? c.decode(Double.self) { self = .double(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case .null: try c.encodeNil()
        case let .bool(v): try c.encode(v)
        case let .int(v): try c.encode(v)
        case let .uint(v): try c.encode(v)
        case let .double(v): try c.encode(v)
        case let .string(v): try c.encode(v)
        case let .array(v): try c.encode(v)
        case let .object(v): try c.encode(v)
        }
    }

    public var int64: Int64? {
        switch self {
        case let .int(v): v
        case let .uint(v): v <= UInt64(Int64.max) ? Int64(v) : nil
        case let .double(v) where v.rounded() == v && abs(v) < 9.2e18: Int64(v)
        default: nil
        }
    }

    public var double: Double? {
        switch self {
        case let .int(v): Double(v)
        case let .uint(v): Double(v)
        case let .double(v): v
        default: nil
        }
    }

    public var string: String? { if case let .string(s) = self { s } else { nil } }
    public var bool: Bool? { if case let .bool(b) = self { b } else { nil } }
    public var object: [String: JSONValue]? { if case let .object(o) = self { o } else { nil } }
    public var array: [JSONValue]? { if case let .array(a) = self { a } else { nil } }

    public subscript(key: String) -> JSONValue? { object?[key] }
}

// Literals, so requests read naturally: ["dbm": 14, "on": true].
extension JSONValue: ExpressibleByStringLiteral, ExpressibleByIntegerLiteral, ExpressibleByFloatLiteral,
    ExpressibleByBooleanLiteral, ExpressibleByArrayLiteral, ExpressibleByDictionaryLiteral, ExpressibleByNilLiteral {
    public init(stringLiteral v: String) { self = .string(v) }
    public init(integerLiteral v: Int64) { self = .int(v) }
    public init(floatLiteral v: Double) { self = .double(v) }
    public init(booleanLiteral v: Bool) { self = .bool(v) }
    public init(arrayLiteral elements: JSONValue...) { self = .array(elements) }
    public init(dictionaryLiteral elements: (String, JSONValue)...) {
        self = .object(Dictionary(elements, uniquingKeysWith: { _, last in last }))
    }
    public init(nilLiteral: ()) { self = .null }
}

/// One recorded device link event.
public struct Record: Sendable, Equatable {
    public var t: Double
    public var event: String
    public var fields: [String: JSONValue]

    public init(t: Double, event: String, fields: [String: JSONValue]) {
        self.t = t
        self.event = event
        self.fields = fields
    }

    /// From a decoded JSON object (a recording line, or a station `record`).
    public init?(json: JSONValue) {
        guard var o = json.object, let t = o["t"]?.double, let event = o["event"]?.string else { return nil }
        o["t"] = nil
        o["event"] = nil
        self.init(t: t, event: event, fields: o)
    }

    public init?(line: Substring) {
        guard let data = line.data(using: .utf8),
              let json = try? JSONDecoder().decode(JSONValue.self, from: data) else { return nil }
        self.init(json: json)
    }

    private func int<T: FixedWidthInteger>(_ key: String) -> T? {
        guard let v = fields[key]?.int64 else { return nil }
        return T(exactly: v)
    }

    /// The RX_FRAME event, if this is a complete rx_frame record.
    public var rxFrame: DeviceLink.RxFrameEvt? {
        guard event == "rx_frame",
              let rx: UInt64 = int("rx_time_us"), let profile: UInt8 = int("profile"),
              let rssi: Int16 = int("rssi_dbm"), let snr: Int8 = int("snr_q4"),
              let ferr: Int32 = int("freq_error_hz"), let status: UInt8 = int("status"),
              let hex = fields["frame"]?.string, let frame = Data(hexString: hex) else { return nil }
        return DeviceLink.RxFrameEvt(rxTimeUs: rx, profile: profile, rssiDbm: rssi, snrQ4: snr,
                                     freqErrorHz: ferr, status: status, frame: frame)
    }

    /// The modem's radio profile this record reports (heartbeat, or a
    /// PROFILE_CHANGED radio event), if any.
    public var modemProfile: Int? {
        switch event {
        case "heartbeat":
            return fields["profile"]?.int64.map(Int.init)
        case "radio_event" where fields["kind"]?.int64 == Int64(DeviceLink.RadioEventKind.PROFILE_CHANGED.rawValue):
            return fields["value"]?.int64.map(Int.init)
        default:
            return nil
        }
    }
}

public enum Recording {
    /// Every record in a .jsonl recording, skipping blank and unreadable lines.
    public static func records(in text: String) -> [Record] {
        text.split(whereSeparator: \.isNewline).compactMap { line in
            let s = line.trimmingCharacters(in: .whitespaces)
            return s.isEmpty ? nil : Record(line: Substring(s))
        }
    }

    public static func records(at url: URL) throws -> [Record] {
        records(in: try String(contentsOf: url, encoding: .utf8))
    }

    /// Feeds every record to a core, as if live. Returns the rx_frames replayed.
    @discardableResult
    public static func replay(_ records: [Record], into core: VehicleCore) -> Int {
        var n = 0
        for r in records where core.handle(record: r) { n += 1 }
        return n
    }
}
