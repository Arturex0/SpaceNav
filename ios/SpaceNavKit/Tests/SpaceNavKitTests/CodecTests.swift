// The generated Swift codecs against the golden vectors protogen writes for
// every language (tests/vectors/*.json), plus CRC-32 and frame checks.

import Foundation
import Testing
@testable import SpaceNavKit

/// The repository root, found from this file's location (ios/SpaceNavKit/Tests/SpaceNavKitTests/).
let repoRoot = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()

func loadJSON(_ url: URL) throws -> JSONValue {
    try JSONDecoder().decode(JSONValue.self, from: Data(contentsOf: url))
}

/// Whether a decoded field equals the JSON value the vector gives for it.
func matches(_ value: WireValue, _ json: JSONValue) -> Bool {
    switch (value, json) {
    case let (.int(v), .int(j)): v == j
    case let (.int(v), .uint(j)): v >= 0 && UInt64(v) == j
    case let (.uint(v), .int(j)): j >= 0 && v == UInt64(j)
    case let (.uint(v), .uint(j)): v == j
    case let (.string(v), .string(j)): v == j
    case let (.bytes(v), .string(j)): v.hexString == j
    default: false
    }
}

@Suite struct GoldenVectors {
    @Test(arguments: [("radio", Radio.shapes), ("device_link", DeviceLink.shapes)])
    func vectors(protocolName: String, shapes: [String: any WirePayload.Type]) throws {
        let doc = try loadJSON(repoRoot.appending(path: "tests/vectors/\(protocolName).json"))
        let vectors = try #require(doc["vectors"]?.array)
        #expect(!vectors.isEmpty)
        var shapesSeen = Set<String>()
        for v in vectors {
            let shape = try #require(v["shape"]?.string)
            let variant = v["variant"]?.string ?? "?"
            let hex = try #require(v["hex"]?.string)
            let fields = try #require(v["fields"]?.object)
            let type = try #require(shapes[shape], "no Swift codec for \(shape)")
            shapesSeen.insert(shape)

            let decoded = try type.init(decoding: try #require(Data(hexString: hex)))
            let values = decoded.fieldValues
            #expect(values.count == fields.count, "\(shape)/\(variant): field count")
            for (name, value) in values {
                let json = try #require(fields[name], "\(shape)/\(variant): missing \(name)")
                #expect(matches(value, json), "\(shape)/\(variant).\(name): \(value) != \(json)")
            }
            #expect(try decoded.encode().hexString == hex, "\(shape)/\(variant): re-encode")
        }
        #expect(shapesSeen == Set(shapes.keys), "every codec has vectors")
    }

    @Test func truncatedPayloadThrows() throws {
        let full = try Radio.StatusMsg().encode()
        #expect(throws: WireError.self) { try Radio.StatusMsg(decoding: full.dropLast()) }
        // A longer payload (a newer minor version appended fields) is accepted.
        #expect(try Radio.StatusMsg(decoding: full + Data([1, 2, 3])) == Radio.StatusMsg())
    }

    @Test func olderMinorPayload() throws {
        // A 1.1 sender's STATUS stops before the 1.2 pad fields: they decode as unknown.
        let full = try Radio.StatusMsg(baroAlt: 1234, padPressure: 84200, padGpsAlt: 156000).encode()
        let old = try Radio.StatusMsg(decoding: full.prefix(Radio.StatusMsg.minSize))
        #expect(old.baroAlt == 1234 && old.padPressure == 0 && old.padGpsAlt == Int32.min)
        #expect(try Radio.StatusMsg(decoding: full).padGpsAlt == 156000)
        #expect(throws: WireError.self) { try Radio.StatusMsg(decoding: full.prefix(Radio.StatusMsg.minSize + 2)) }
    }
}

@Suite struct FrameChecks {
    @Test func crc32() {
        #expect(CRC32.checksum(Array("123456789".utf8)) == 0xCBF4_3926)
        #expect(CRC32.checksum([UInt8]()) == 0)
    }

    func sampleFrame() throws -> Data {
        let header = Radio.FrameHeader(version: UInt8(Radio.protoMajor), type: UInt8(Radio.MSG_BEACON),
                                       vehicleId: 1, flags: RadioFrame.makeFlags(direction: 0, profile: 1),
                                       seq: 42, boot: 3, timeMs: 1234, state: 5)
        return try RadioFrame.build(header: header, payload: Radio.BeaconMsg(batteryMv: 7400).encode())
    }

    @Test func roundTrip() throws {
        let frame = try RadioFrame.parse(try sampleFrame())
        #expect(frame.header.seq == 42)
        #expect(RadioFrame.flagsProfile(frame.header.flags) == 1)
        let beacon = try #require(try frame.message() as? Radio.BeaconMsg)
        #expect(beacon.batteryMv == 7400)
    }

    @Test func rejects() throws {
        var raw = try sampleFrame()
        #expect(throws: RadioFrame.FrameError.tooShort) { try RadioFrame.parse(raw.prefix(10)) }
        raw[raw.count - 1] ^= 0xFF
        #expect(throws: RadioFrame.FrameError.badCRC) { try RadioFrame.parse(raw) }
        raw = try sampleFrame()
        raw[0] = 9
        #expect(throws: RadioFrame.FrameError.badVersion) { try RadioFrame.parse(raw) }
    }

    @Test func enumNames() {
        #expect(Radio.FlightState(3).description == "ASCENT")
        #expect(Radio.FlightState(77).description == "77")
        #expect(Radio.FaultBits(rawValue: 0x41).names == ["IMU", "RADIO"])
    }
}
