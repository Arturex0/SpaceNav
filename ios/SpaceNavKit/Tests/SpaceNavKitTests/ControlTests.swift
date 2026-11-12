// Phase 3: pre-arm checks, the command log, arming, modem and station
// requests - against fake_station.py where the station is involved.

import Foundation
import Testing
@testable import SpaceNavKit

@Suite struct ArmCheckTests {
    func vehicle(state: Radio.FlightState, flags: Radio.SysFlags, faults: Radio.FaultBits = [], heardAt t: Double) -> VehicleModel {
        var v = VehicleModel(id: 1)
        v.state = state.rawValue
        let status = Radio.StatusMsg(faults: UInt32(faults.rawValue), sysFlags: UInt8(flags.rawValue))
        let header = Radio.FrameHeader(version: 1, type: UInt8(Radio.MSG_STATUS), vehicleId: 1, state: UInt8(state.rawValue))
        v.latest["status"] = Telemetry(vehicleId: 1, hostTime: t, header: header, typeName: "status", message: status,
                                       rssiDbm: -50, snrDB: 8, freqErrorHz: 0, profile: 0, raw: Data())
        return v
    }

    func check(_ v: VehicleModel?, now: Double = 100, mayCommand: Bool = true) -> [String] {
        ArmCheck.blockers(connected: true, mayCommand: mayCommand, stationHasKey: true, modemConnected: true, vehicle: v, now: now)
    }

    @Test func readyVehicleMayArm() {
        #expect(check(vehicle(state: .STANDBY, flags: .ARM_READY, heardAt: 99)).isEmpty)
    }

    @Test func eachBlockerIsNamed() {
        #expect(check(nil) == ["No vehicle heard yet."])
        #expect(check(vehicle(state: .STANDBY, flags: .ARM_READY, heardAt: 99), mayCommand: false).first?.contains("only watch") == true)
        #expect(check(vehicle(state: .ARMED, flags: .ARM_READY, heardAt: 99)) == ["The vehicle is in ARMED, not STANDBY."])
        #expect(check(vehicle(state: .STANDBY, flags: .ARM_READY, heardAt: 80)).first?.hasPrefix("Last STATUS was 20 s ago") == true)
        #expect(check(vehicle(state: .STANDBY, flags: [], faults: [.GPS, .LOG_SPACE_LOW], heardAt: 99)) == ["Not arm-ready: GPS fault."])
        #expect(ArmCheck.blockers(connected: false, mayCommand: true, stationHasKey: true, modemConnected: true,
                                  vehicle: nil, now: 0) == ["Not connected to the station."])
    }
}

@Suite(.serialized, .enabled(if: FakeStation.available, "needs Python with websockets"))
struct ControlTests {
    @MainActor
    func connected() async throws -> (FakeStation, StationSession) {
        let station = try FakeStation()
        let session = StationSession(address: "127.0.0.1:\(station.port)")
        session.start()
        try await until(10, "vehicle 1") { session.connection == .connected && session.vehicles[1]?.latest["status"] != nil }
        return (station, session)
    }

    @Test @MainActor func armThroughTheStation() async throws {
        let (station, session) = try await connected()
        defer { session.stop(); station.stop() }
        #expect(ArmCheck.blockers(session: session, vehicleId: 1).isEmpty)

        let entry = await session.run(vehicle: 1, words: ["arm"])
        #expect(entry.ok == true)
        #expect(entry.result?.resultName == "OK")
        #expect(session.commandLog.last?.ok == true)
        #expect(session.commandLog.last?.what == "vehicle 1: arm")
        // The fake rocket now reports ARMED, so arming again is blocked.
        try await until(5, "ARMED") { session.vehicles[1]?.state == Radio.FlightState.ARMED.rawValue }
        #expect(ArmCheck.blockers(session: session, vehicleId: 1) == ["The vehicle is in ARMED, not STANDBY."])
    }

    @Test @MainActor func refusalsAreLogged() async throws {
        let (station, session) = try await connected()
        defer { session.stop(); station.stop() }
        #expect(await session.run(vehicle: 1, words: ["warp", "9"]).ok == false)
        let entry = try #require(session.commandLog.last)
        #expect(entry.ok == false)
        #expect(entry.outcome?.contains("unknown command") == true)
    }

    @Test @MainActor func modemAndStationSettings() async throws {
        let (station, session) = try await connected()
        defer { session.stop(); station.stop() }
        // (The fake modem answers set_profile but not set_tx_power.)
        #expect(await session.perform("modem profile FLIGHT", "device",
                                      ["request": "set_profile", "fields": ["profile": 0]]).ok == true)
        #expect(await session.perform("modem profile 7", "device",
                                      ["request": "set_profile", "fields": ["profile": 7]]).ok == false)
        let before = try #require(await session.perform("read settings", "settings", ["values": .null]).reply)
        #expect(before["settings"]?["manual_position"]?.bool == false)
        let after = try #require(await session.perform("set station position", "settings", ["values": [
            "manual_position": true, "station_lat": 35.3466, "station_lon": -117.8089, "station_alt_m": 620.0]]).reply)
        #expect(after["settings"]?["manual_position"]?.bool == true)
        #expect(after["settings"]?["station_lat"]?.double == 35.3466)
        // The fake station isn't a service, so it refuses to restart - with a reason.
        #expect(await session.perform("restart station", "station", ["action": "restart"]).ok == false)
        #expect(session.commandLog.last?.outcome?.contains("can't restart") == true)
    }
}
