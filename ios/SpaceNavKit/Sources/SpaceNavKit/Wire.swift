// Little-endian field reader/writer used by the generated protocol codecs
// (Generated/*.swift). Same rules as ground/spacenav_ground/proto/_wire.py:
// trailing bytes are ignored (newer minor versions append fields), running
// out of bytes is an error.

import Foundation

public enum WireError: Error, Equatable, CustomStringConvertible {
    case truncated(need: Int, have: Int)
    case blobTooLong(length: Int, max: Int)
    case tooLong(field: String, length: Int, max: Int)
    case wrongLength(expected: Int, got: Int)
    case notASCII(String)

    public var description: String {
        switch self {
        case let .truncated(need, have): "payload truncated: need \(need) bytes, have \(have)"
        case let .blobTooLong(length, max): "blob length \(length) exceeds \(max)"
        case let .tooLong(field, length, max): "\(field) of \(length) bytes exceeds \(max)"
        case let .wrongLength(expected, got): "expected exactly \(expected) bytes, got \(got)"
        case let .notASCII(s): "\(s.debugDescription) is not ASCII"
        }
    }
}

/// One decoded field value, for generic display and tests.
public enum WireValue: Equatable, Sendable, CustomStringConvertible {
    case int(Int64)
    case uint(UInt64)
    case string(String)
    case bytes(Data)

    public var description: String {
        switch self {
        case let .int(v): String(v)
        case let .uint(v): String(v)
        case let .string(s): s
        case let .bytes(d): d.hexString
        }
    }
}

/// A generated message payload or struct.
public protocol WirePayload: Sendable {
    static var shapeName: String { get }
    static var minSize: Int { get }
    static var maxSize: Int { get }
    init(decoding data: Data) throws
    func encode() throws -> Data
    var fieldValues: [(name: String, value: WireValue)] { get }
}

public struct WireReader {
    private let bytes: [UInt8]
    private(set) var position = 0

    public init(_ data: Data) { bytes = [UInt8](data) }

    /// No bytes left - an older sender stopped before the appended fields.
    public var isAtEnd: Bool { position >= bytes.count }

    private mutating func take(_ n: Int) throws -> ArraySlice<UInt8> {
        guard position + n <= bytes.count else { throw WireError.truncated(need: position + n, have: bytes.count) }
        defer { position += n }
        return bytes[position ..< position + n]
    }

    public mutating func int<T: FixedWidthInteger>(_: T.Type) throws -> T {
        var v: T = 0
        for (i, b) in try take(MemoryLayout<T>.size).enumerated() {
            v |= T(truncatingIfNeeded: b) << (8 * i)
        }
        return v
    }

    public mutating func chars(_ length: Int) throws -> String {
        let raw = try take(length)
        let text = raw.prefix { $0 != 0 }
        return String(decoding: text.map { $0 < 0x80 ? $0 : UInt8(ascii: "?") }, as: UTF8.self)
    }

    public mutating func fixed(_ length: Int) throws -> Data { Data(try take(length)) }

    public mutating func blob(_ maxLength: Int) throws -> Data {
        let n = Int(try int(UInt8.self))
        guard n <= maxLength else { throw WireError.blobTooLong(length: n, max: maxLength) }
        return Data(try take(n))
    }
}

public struct WireWriter {
    public private(set) var data = Data()

    public init() {}

    public mutating func int<T: FixedWidthInteger>(_ v: T) {
        withUnsafeBytes(of: v.littleEndian) { data.append(contentsOf: $0) }
    }

    public mutating func chars(_ s: String, _ length: Int) throws {
        guard s.utf8.allSatisfy({ $0 < 0x80 }) else { throw WireError.notASCII(s) }
        let raw = Array(s.utf8)
        guard raw.count <= length else { throw WireError.tooLong(field: "chars", length: raw.count, max: length) }
        data.append(contentsOf: raw)
        data.append(contentsOf: [UInt8](repeating: 0, count: length - raw.count))
    }

    public mutating func fixed(_ d: Data, _ length: Int) throws {
        guard d.count == length else { throw WireError.wrongLength(expected: length, got: d.count) }
        data.append(d)
    }

    public mutating func blob(_ d: Data, _ maxLength: Int) throws {
        guard d.count <= maxLength else { throw WireError.blobTooLong(length: d.count, max: maxLength) }
        data.append(UInt8(d.count))
        data.append(d)
    }
}

extension Data {
    /// Lowercase hex, like Python's bytes.hex().
    public var hexString: String { map { String(format: "%02x", $0) }.joined() }

    /// Parses hex (as written by bytes.hex()); nil if malformed.
    public init?(hexString: String) {
        let chars = Array(hexString.utf8)
        guard chars.count % 2 == 0 else { return nil }
        var out = Data(capacity: chars.count / 2)
        func nibble(_ c: UInt8) -> UInt8? {
            switch c {
            case 0x30 ... 0x39: c - 0x30
            case 0x61 ... 0x66: c - 0x61 + 10
            case 0x41 ... 0x46: c - 0x41 + 10
            default: nil
            }
        }
        var i = 0
        while i < chars.count {
            guard let hi = nibble(chars[i]), let lo = nibble(chars[i + 1]) else { return nil }
            out.append(hi << 4 | lo)
            i += 2
        }
        self = out
    }
}
