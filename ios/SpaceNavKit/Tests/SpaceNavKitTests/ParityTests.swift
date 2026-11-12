// VehicleCore must make exactly what the Python StationCore makes of the
// same recording. Fixtures/ is written by Tests/make_parity_fixture.py
// (the sample flight with lost, duplicated, corrupted frames and a reboot).

import Foundation
import Testing
@testable import SpaceNavKit

@Suite struct Parity {
    let fixtures = repoRoot.appending(path: "ios/SpaceNavKit/Tests/SpaceNavKitTests/Fixtures")

    func optInt(_ j: JSONValue?) -> Int? { j?.int64.map(Int.init) }

    func counts(_ j: JSONValue?) -> [String: Int] {
        (j?.object ?? [:]).compactMapValues { $0.int64.map(Int.init) }
    }

    func close(_ a: Double?, _ b: JSONValue?) -> Bool {
        switch (a, b?.double) {
        case (nil, nil): true
        case let (x?, y?): abs(x - y) < 1e-9 * max(1, abs(y))
        default: false
        }
    }

    @Test func sameAsPython() throws {
        let expected = try loadJSON(fixtures.appending(path: "parity_expected.json"))
        let records = try Recording.records(at: fixtures.appending(path: "parity.jsonl"))

        let core = VehicleCore()
        var tel: [Telemetry] = []
        core.subscribe { tel.append($0) }
        Recording.replay(records, into: core)

        #expect(core.rejected == counts(expected["rejected"]))
        #expect(tel.count == optInt(expected["telemetry"]))
        #expect(tel.filter(\.duplicate).count == optInt(expected["telemetry_duplicates"]))
        #expect(tel.filter(\.repeatEvent).count == optInt(expected["repeat_events"]))
        let typeCounts = Dictionary(grouping: tel, by: \.typeName).mapValues(\.count)
        #expect(typeCounts == counts(expected["type_counts"]))

        let vehicles = try #require(expected["vehicles"]?.object)
        #expect(Set(core.vehicles.keys.map(String.init)) == Set(vehicles.keys))
        for (id, e) in vehicles {
            let vs = try #require(core.vehicles[Int(id)!])
            let st = vs.stats
            #expect(st.received == optInt(e["received"]))
            #expect(st.lost == optInt(e["lost"]))
            #expect(st.duplicates == optInt(e["duplicates"]))
            #expect(st.reboots == optInt(e["reboots"]))
            #expect(st.rejected == counts(e["rejected"]))
            #expect(st.lastRssiDbm == optInt(e["last_rssi_dbm"]))
            #expect(close(st.lastSnrDB, e["last_snr_db"]))
            #expect(close(st.lastMarginDB, e["last_margin_db"]))
            #expect(close(st.lastRxHostTime, e["last_rx_host_time"]))
            #expect(vs.boot == optInt(e["boot"]))
            #expect(vs.lastSeq == optInt(e["last_seq"]))
            #expect(vs.nonce.map(Int.init) == optInt(e["nonce"]))
            #expect(vs.flightState == optInt(e["flight_state"]))
            #expect(Int(vs.unixTimeAtBoot) == optInt(e["unix_time_at_boot"]))
            #expect(close(vs.frameIntervalS, e["frame_interval_s"]))
            #expect(vs.lastStatus.map { Int($0.batteryMv) } == optInt(e["last_status_battery_mv"]))
        }
    }
}
