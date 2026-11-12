// Catching up on a station's history: the station keeps up to 50 000
// records, sent in chunks of 500. The app must get through them quickly.

import Foundation
import Testing
@testable import SpaceNavKit

/// A record of one received FLIGHT frame from vehicle 1.
func flightRecord(seq: Int, t: Double, lat: Int32 = 353_466_000, lon: Int32 = -1_178_089_000, alt: Int32 = 62_000) -> Record {
    let header = Radio.FrameHeader(version: 1, type: UInt8(Radio.MSG_FLIGHT), vehicleId: 1,
                                   flags: RadioFrame.makeFlags(direction: 0, profile: 0),
                                   seq: UInt16(seq & 0xFFFF), boot: 1, timeMs: UInt32(seq * 100), state: 3)
    let msg = Radio.FlightMsg(baroAlt: Int32(seq), velZ: 100, accelAxial: 150, lat: lat, lon: lon, gpsAlt: alt,
                              gpsFixSats: (2 << 5) | 9, gpsAge: 10, batteryMv: 8000)
    let frame = try! RadioFrame.build(header: header, payload: msg.encode())
    return Record(t: t, event: "rx_frame", fields: [
        "rx_time_us": .int(Int64(seq) * 100_000), "profile": 0, "rssi_dbm": -60, "snr_q4": 30,
        "freq_error_hz": 0, "status": 1, "frame": .string(frame.hexString)])
}

@Suite struct IngestTests {
    /// The cost of a record must not grow with what's already stored
    /// (it once copied every stored series per record: 20 s for 50 000).
    @Test @MainActor func costPerRecordStaysFlat() async {
        let records = (0 ..< 50_000).map { flightRecord(seq: $0, t: 1_000 + Double($0) * 0.1) }
        let session = StationSession(address: "test")
        var times: [Double] = []
        for i in stride(from: 0, to: records.count, by: 500) {
            let start = Date()
            session.ingest(Array(records[i ..< min(i + 500, records.count)]))
            times.append(Date().timeIntervalSince(start))
            await Task.yield()       // as the app does, so other tests' main-actor work runs too
        }
        let first = times.prefix(20).reduce(0, +), last = times.suffix(20).reduce(0, +)
        let v = session.vehicles[1]
        #expect(v?.stats.received == 50_000)
        #expect((v?.series["baro_alt"]?.v.count ?? 0) <= Series.maxPoints + Series.slack)
        #expect(v?.series["baro_alt"]?.v.last == 49_999 / 100.0)
        #expect(v?.track.count ?? 0 <= VehicleModel.maxTrack + Series.slack)
        #expect(session.frames.count == StationSession.maxFrames)
        #expect(session.frames.last?.seq == 49_999 & 0xFFFF)
        #expect(last < 2.5 * first, "first 10 000: \(first) s, last 10 000: \(last) s")
        print(String(format: "ingest of 50 000 records: %.2f s (first 10k %.2f s, last 10k %.2f s)",
                     times.reduce(0, +), first, last))
    }
}
