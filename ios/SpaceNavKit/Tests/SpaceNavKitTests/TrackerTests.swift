// The tracker model, the sky-direction conversion (inverse of the
// station's mount_angles), and driving the fake station's tracker.

import Foundation
import Testing
@testable import SpaceNavKit

@Suite struct TrackerModelTests {
    @Test func skyDirection() {
        // Upright: front + north; tilt 30° from vertical = 60° above the horizon.
        let a = TrackerModel.skyDirection(mountAz: 10, tilt: 30, north: 100)
        #expect(abs(a.azimuth - 110) < 1e-9 && abs(a.elevation - 60) < 1e-9)
        // Flipped (leaning over the top): the other way round.
        let b = TrackerModel.skyDirection(mountAz: 10, tilt: -30, north: 100)
        #expect(abs(b.azimuth - 290) < 1e-9 && abs(b.elevation - 60) < 1e-9)
        // Unwrapped mount azimuths (it turns forever) come back to 0..<360.
        #expect(abs(TrackerModel.skyDirection(mountAz: 654.179, tilt: 45, north: 0).azimuth - 294.179) < 1e-6)
        #expect(abs(TrackerModel.skyDirection(mountAz: -30, tilt: 90, north: 0).azimuth - 330) < 1e-9)
    }

    @Test func fromStationJSON() throws {
        // As captured from the real station (docs: tracker_status).
        let json = try JSONDecoder().decode(JSONValue.self, from: Data("""
        {"type": "tracker_status", "connected": true, "port": "/dev/ttyACM3",
         "status": {"device_time_us": 4289597997, "state": 1, "fault": 0, "flags": 742, "az": 24474, "el": -90004,
                    "az_target": 24480, "el_target": -90000, "az_speed": 0, "el_speed": 0, "az_steps": 1374, "el_steps": -7074},
         "follow": 0, "follow_note": "", "flipped": true,
         "aim": {"vehicle": 1, "azimuth_deg": 114.18, "elevation_deg": -86.3, "range_m": 18.7}}
        """.utf8))
        let t = try #require(TrackerModel(json: json))
        #expect(t.connected && t.port == "/dev/ttyACM3")
        #expect(t.state == .IDLE && !t.hasFault)
        #expect(t.az == 24.474 && t.el == -90.004)
        #expect(t.homed && t.enabled && t.driversOK)        // 742 = EL_HOMED | EL_SWITCH | ENABLED | drivers OK
        #expect(t.follow == nil)
        #expect(t.aimAzimuth == 114.18)
        #expect(TrackerModel(json: .null) == nil)
    }
}

@Suite(.serialized, .enabled(if: FakeStation.available, "needs Python with websockets"))
struct TrackerControlTests {
    @Test @MainActor func jogStopAndCalibrate() async throws {
        let station = try FakeStation()
        let session = StationSession(address: "127.0.0.1:\(station.port)")
        session.start()
        defer { session.stop(); station.stop() }
        try await until(10, "tracker") { session.trackerModel?.connected == true && session.trackerModel?.az != nil }

        // Jog azimuth +15°: the fake moves at 30°/s and reports as it goes.
        #expect(await session.perform("jog", "tracker", ["action": "jog", "axis": "az", "deg": 15]).ok == true)
        try await until(10, "moved to 15°") { abs((session.trackerModel?.az ?? 0) - 15) < 0.01 }
        try await until(10, "idle") { session.trackerModel?.state == .IDLE }

        // Calibrate north: the front (mount az 15°) faces true 100° -> offset 85°.
        #expect(await session.perform("calibrate", "tracker", ["action": "calibrate_north", "true_az": 100]).ok == true)
        await session.refreshSettings()
        #expect(abs(session.trackerNorth - 85) < 0.01)
        // The fake is parked at tilt -90° (the home switch): the horizon behind the front.
        let p = try #require(session.trackerModel?.pointing(north: session.trackerNorth))
        #expect(abs(p.azimuth - 280) < 0.05 && abs(p.elevation) < 0.05)

        // Emergency stop: motors off, fault until enabled again.
        #expect(await session.perform("E-stop", "tracker", ["action": "stop", "emergency": true]).ok == true)
        try await until(10, "E-stop fault") { session.trackerModel?.fault == .ESTOP }
        #expect(session.trackerModel?.enabled == false)
        #expect(await session.perform("enable", "tracker", ["action": "enable", "enabled": true]).ok == true)
        try await until(10, "cleared") { session.trackerModel?.hasFault == false && session.trackerModel?.enabled == true }

        // Follow a vehicle, then stop following.
        #expect(await session.perform("follow", "tracker", ["action": "follow", "vehicle": 1]).ok == true)
        try await until(10, "following") { session.trackerModel?.follow == 1 }
        #expect(await session.perform("unfollow", "tracker", ["action": "follow", "vehicle": 0]).ok == true)
        try await until(10, "not following") { session.trackerModel?.follow == nil }
    }
}
