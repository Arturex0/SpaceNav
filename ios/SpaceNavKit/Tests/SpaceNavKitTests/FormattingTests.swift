// Formatting and the battery estimate. Expected values come from the Python
// originals (app/formatting.py, app/battery.py) run on the same inputs.

import Foundation
import Testing
@testable import SpaceNavKit

@Suite struct BatteryTests {
    @Test func dischargingPack() throws {
        let ts = (0 ... 20).map { Double($0) * 30 }
        let vs = (0 ... 20).map { 8.3 - 0.004 * Double($0) }
        let e = try #require(Battery.estimate(times: ts, volts: vs))
        #expect(e.cells == 2)
        #expect(abs(e.soc! - 90) < 1e-9)
        #expect(abs(e.remainingS! - 10800) < 1e-6)
        #expect(abs(e.drainPctPerH! - 30) < 1e-9)
        #expect(e.summary == "8.22 V, 2S LiPo ~90 %, ~3 h 00 min left")
    }

    @Test func notALipoAndTooLittleData() throws {
        #expect(Battery.estimate(times: [0, 1], volts: [5, 5])?.summary
            == "5.00 V (2.50 V per cell for 2S: not a LiPo pack - set the cell count, or it's on external power)")
        #expect(Battery.estimate(times: [0], volts: [7.6])?.summary == "7.60 V, 2S LiPo ~40 %, time left: measuring…")
        #expect(Battery.estimate(times: [], volts: []) == nil)
    }

    @Test func curveAndDurations() {
        #expect(abs(Battery.socPercent(3.86) - 57.5) < 1e-9)
        #expect(Battery.formatDuration(4000) == "1 h 07 min")
        #expect(Battery.formatDuration(7300) == "2 h 02 min")
    }
}

@Suite struct FormattingTests {
    @Test func conversions() {
        #expect(Fmt.degrees(Int32.min) == nil)
        #expect(Fmt.degrees(353_466_000) == 35.3466)
        #expect(Fmt.cmToM(12345) == 123.45)
        #expect(Fmt.batteryV(0) == nil)
        #expect(Fmt.fixAndSats(0b010_01100) == ("3D", 12))
        #expect(Fmt.num(nil) == "—")
        #expect(Fmt.num(3.14159, 2, "V") == "3.14 V")
        #expect(Fmt.age(nil) == "never")
        #expect(Fmt.age(0.5) == "just now")
        #expect(Fmt.age(42) == "42 s ago")
    }

    @Test func faults() {
        #expect(Fmt.faultNames(0x10) == ["LOG_SPACE_LOW"])
        #expect(!Fmt.hasCriticalFault(0x10))        // low log space doesn't block arming
        #expect(Fmt.hasCriticalFault(0x02))         // GPS does
    }

    @Test func summaries() {
        let ack = Radio.AckMsg(ackSeq: 7, command: UInt8(Radio.Command.PING.rawValue), result: 0)
        #expect(Fmt.summary(ack) == "PING -> OK (cmd seq 7)")
        #expect(Fmt.summary(nil) == "(unknown message type)")
    }

    @Test func stationURLs() {
        #expect(StationProtocol.url(for: "192.168.4.1")?.absoluteString == "ws://192.168.4.1:8765")
        #expect(StationProtocol.url(for: "spacenav-gs:9000")?.absoluteString == "ws://spacenav-gs:9000")
        #expect(StationProtocol.url(for: "ws://x:1")?.absoluteString == "ws://x:1")
        #expect(StationProtocol.url(for: " ") == nil)
    }
}
