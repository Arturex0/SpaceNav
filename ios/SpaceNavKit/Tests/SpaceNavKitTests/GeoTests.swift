// Distances, bearings, position fixes and chart decimation.

import Foundation
import Testing
@testable import SpaceNavKit

@Suite struct GeoTests {
    @Test func distanceAndBearing() {
        // 0.009° of latitude north ≈ 1 km (the same case as ground/tests/test_station.py's Geo test).
        let d = Geo.distance(lat1: 35.3466, lon1: -117.8089, lat2: 35.3556, lon2: -117.8089)
        #expect(abs(d - 1000.8) < 1.5)
        #expect(abs(Geo.bearing(lat1: 35.3466, lon1: -117.8089, lat2: 35.3556, lon2: -117.8089)) < 0.01)
        #expect(abs(Geo.bearing(lat1: 0, lon1: 0, lat2: 0, lon2: 1) - 90) < 1e-9)
        #expect(abs(Geo.bearing(lat1: 0, lon1: 0, lat2: -1, lon2: 0) - 180) < 1e-9)
        #expect(abs(Geo.bearing(lat1: 0, lon1: 0, lat2: 0, lon2: -1) - 270) < 1e-9)
        // London -> Paris, a well-known pair: 343.5 km, initial bearing 148.1°.
        #expect(abs(Geo.distance(lat1: 51.5074, lon1: -0.1278, lat2: 48.8566, lon2: 2.3522) / 1000 - 343.5) < 1)
        #expect(abs(Geo.bearing(lat1: 51.5074, lon1: -0.1278, lat2: 48.8566, lon2: 2.3522) - 148.1) < 0.2)
    }

    @Test func compassAndText() {
        #expect(Geo.compassPoint(0) == "N")
        #expect(Geo.compassPoint(350) == "N")
        #expect(Geo.compassPoint(44) == "NE")
        #expect(Geo.compassPoint(225) == "SW")
        #expect(Geo.formatDistance(850.4) == "850 m")
        #expect(Geo.formatDistance(2440) == "2.4 km")
    }

    @Test func positionFix() {
        let fix = PositionFix(Radio.BeaconMsg(lat: 353_466_000, lon: -1_178_089_000, gpsAlt: 62_000, gpsFixSats: (2 << 5) | 7))
        #expect(fix?.lat == 35.3466)
        #expect(fix?.satellites == 7)
        #expect(fix?.alt == 620)
        // No fix, or unknown coordinates: no position.
        #expect(PositionFix(Radio.BeaconMsg(lat: 353_466_000, lon: -1_178_089_000, gpsFixSats: 7)) == nil)
        #expect(PositionFix(Radio.StatusMsg(lat: Int32.min, lon: Int32.min, gpsFixSats: 2 << 5)) == nil)
        #expect(PositionFix(Radio.AckMsg()) == nil)
    }

    @Test func decimationKeepsPeaks() {
        let t = (0 ..< 10_000).map(Double.init)
        var v = t.map { sin($0 / 500) }
        v[7_777] = 50                                 // a spike, like apogee in a noisy series
        let d = Decimate.minMax(t: t[...], v: v[...], buckets: 300)
        #expect(d.count <= 600)
        #expect(d.contains { $0.v == 50 && $0.t == 7_777 })
        #expect(zip(d, d.dropFirst()).allSatisfy { $0.t <= $1.t })
        // Short series pass through unchanged.
        #expect(Decimate.minMax(t: t[..<100], v: v[..<100], buckets: 300).count == 100)
    }

    @Test @MainActor func trackFollowsFixes() {
        let session = StationSession(address: "test")
        session.ingest((0 ..< 10).map { flightRecord(seq: $0, t: Double($0), lat: 353_466_000 + Int32($0) * 100) })
        let track = session.vehicles[1]?.track ?? []
        #expect(track.count == 10)
        #expect(track.last?.lat == 35.3466 + 9 * 1e-5)
    }
}
