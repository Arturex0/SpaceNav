// Radio link frames - same layout and checks as common/proto/radio_frame.c
// and ground/spacenav_ground/radio_frame.py:
//
//     FrameHeader (12 B) | message payload | CRC-32 (4 B, little-endian)

import Foundation

public enum RadioFrame {
    public static let headerSize = Radio.FrameHeader.minSize
    public static let crcSize = 4
    public static let overhead = headerSize + crcSize
    public static let maxSize = 255
    public static let maxPayload = maxSize - overhead

    public static let dirDown = 0   // vehicle -> ground
    public static let dirUp = 1     // ground -> vehicle

    /// Why a frame failed validation. Raw values match the Python reasons.
    public enum FrameError: String, Error, Sendable {
        case tooShort = "too_short"
        case badVersion = "bad_version"
        case badCRC = "bad_crc"
    }

    public static func makeFlags(direction: Int, profile: Int, countdown: Int = 0, target: Int = 0) -> UInt8 {
        UInt8((direction & 1) | ((profile & 3) << 1) | ((countdown & 3) << 3) | ((target & 3) << 5))
    }

    public static func flagsDir(_ flags: UInt8) -> Int { Int(flags & 1) }
    public static func flagsProfile(_ flags: UInt8) -> Int { Int(flags >> 1) & 3 }
    public static func flagsCountdown(_ flags: UInt8) -> Int { Int(flags >> 3) & 3 }
    public static func flagsTarget(_ flags: UInt8) -> Int { Int(flags >> 5) & 3 }

    /// A received frame that passed validation.
    public struct Frame: Sendable {
        public let header: Radio.FrameHeader
        public let payload: Data
        public let raw: Data

        public var direction: Int { RadioFrame.flagsDir(header.flags) }

        /// The decoded payload, or nil for a message type this version
        /// doesn't know. Throws if a known type is too short.
        public func message() throws -> (any WirePayload)? {
            guard let type = Radio.messages[Int(header.type)] else { return nil }
            return try type.init(decoding: payload)
        }
    }

    public static func build(header: Radio.FrameHeader, payload: Data) throws -> Data {
        guard payload.count <= maxPayload else {
            throw WireError.tooLong(field: "payload", length: payload.count, max: maxPayload)
        }
        var body = try header.encode() + payload
        var w = WireWriter()
        w.int(CRC32.checksum(body))
        body.append(w.data)
        return body
    }

    public static func parse(_ raw: Data) throws(FrameError) -> Frame {
        let bytes = [UInt8](raw)
        guard bytes.count >= overhead, bytes.count <= maxSize else { throw .tooShort }
        guard Int(bytes[0]) == Radio.protoMajor else { throw .badVersion }
        let body = bytes[..<(bytes.count - crcSize)]
        let tail = bytes[(bytes.count - crcSize)...]
        let stored = tail.enumerated().reduce(UInt32(0)) { $0 | UInt32($1.element) << (8 * $1.offset) }
        guard CRC32.checksum(body) == stored else { throw .badCRC }
        // The header is fixed-size and present (length checked above), so this can't fail.
        let header = try! Radio.FrameHeader(decoding: Data(body.prefix(headerSize)))
        return Frame(header: header, payload: Data(body.dropFirst(headerSize)), raw: Data(bytes))
    }
}
