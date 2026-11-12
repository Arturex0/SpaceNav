// StationClient and StationSession against the real station server code:
// Tests/fake_station.py runs spacenav_ground.station.server.Station with a
// fake modem and vehicle on localhost. Skipped when no Python with
// `websockets` is found (the repo's .venv, or python3 on PATH).

import Foundation
import Testing
@testable import SpaceNavKit

/// One fake station process. Stops when the test drops it (stdin closes).
final class FakeStation: @unchecked Sendable {
    let process = Process()
    let stdin = Pipe()
    let port: Int

    static let python: String? = {
        let onPath = (ProcessInfo.processInfo.environment["PATH"] ?? "").split(separator: ":").map { "\($0)/python3" }
        let candidates = [repoRoot.appending(path: ".venv/bin/python").path] + onPath
            + ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
        return candidates.first { path in
            guard FileManager.default.isExecutableFile(atPath: path) else { return false }
            let p = Process()
            p.executableURL = URL(fileURLWithPath: path)
            p.arguments = ["-c", "import websockets"]
            p.standardOutput = FileHandle.nullDevice
            p.standardError = FileHandle.nullDevice
            do { try p.run() } catch { return false }
            p.waitUntilExit()
            return p.terminationStatus == 0
        }
    }()

    static var available: Bool { python != nil }

    init(port: Int = 0) throws {
        let out = Pipe()
        process.executableURL = URL(fileURLWithPath: Self.python!)
        process.arguments = [repoRoot.appending(path: "ios/SpaceNavKit/Tests/fake_station.py").path,
                             "--port", "\(port)", "--interval", "0.1"]
        process.standardInput = stdin
        process.standardOutput = out
        process.standardError = FileHandle.nullDevice
        try process.run()
        // First line: "PORT <n>"
        var line = Data()
        while true {
            let byte = out.fileHandleForReading.readData(ofLength: 1)
            if byte.isEmpty || byte == Data("\n".utf8) { break }
            line.append(byte)
        }
        let text = String(decoding: line, as: UTF8.self)
        guard text.hasPrefix("PORT "), let p = Int(text.dropFirst(5)) else {
            process.terminate()
            throw StationError("failed", "fake station didn't start: \(text)")
        }
        self.port = p
    }

    var url: URL { URL(string: "ws://127.0.0.1:\(port)")! }

    func stop() {
        try? stdin.fileHandleForWriting.close()
        process.waitUntilExit()
    }

    deinit { if process.isRunning { process.terminate() } }
}

/// Waits until `cond` holds (polling), or fails the test after `timeout` seconds.
@MainActor
func until(_ timeout: Double = 10, _ what: String, _ cond: @MainActor () -> Bool) async throws {
    let end = Date().addingTimeInterval(timeout)
    while !cond() {
        if Date() > end { throw StationError("timeout", "timed out waiting for \(what)") }
        try await Task.sleep(for: .milliseconds(50))
    }
}

@Suite(.serialized, .enabled(if: FakeStation.available, "needs Python with websockets"))
struct StationTests {
    @Test func clientSpeaksTheProtocol() async throws {
        let station = try FakeStation()
        defer { station.stop() }
        let client = StationClient(url: station.url)
        let hello = try await client.connect()
        #expect(hello["protocol"]?.int64 == 1)
        #expect(await client.mayCommand)
        #expect(await client.stationHasKey)
        #expect(hello["modem"]?["connected"]?.bool == true)

        // History, then live records, decoded by the same core as a recording.
        let core = VehicleCore()
        var historyDone = false
        var frames = 0
        for await event in client.events {
            switch event {
            case .historyDone: historyDone = true
            case let .records(rs): frames += rs.filter { core.handle(record: $0) }.count
            default: break
            }
            if historyDone && frames >= 3 { break }
        }
        #expect(core.vehicles[1]?.nonce == 0xCAFE_F00D)

        // A command, signed by the station and answered by the fake vehicle.
        let r = try await client.command(vehicle: 1, words: ["ping"], timeout: 20)
        #expect(r["result_name"]?.string == "OK")

        // Refusals come back as StationError with the station's kind.
        await #expect(throws: StationError.self) { try await client.command(vehicle: 1, words: ["fly-to-mars"]) }
        do {
            _ = try await client.command(vehicle: 1, words: ["fly-to-mars"])
        } catch let e as StationError {
            #expect(e.kind == StationError.badRequest)
        }

        #expect(try await client.device("get_status") != nil)
        await client.close()
    }

    @Test @MainActor func sessionFollowsAndReconnects() async throws {
        var station = try FakeStation()
        let port = station.port
        let session = StationSession(address: "127.0.0.1:\(port)")
        session.start()
        defer { session.stop() }

        try await until(10, "connected with vehicle 1") {
            session.connection == .connected && session.historyLoaded && session.vehicles[1]?.latest["status"] != nil
        }
        #expect(session.mayCommand)
        #expect(session.vehicles[1]?.series["rssi"]?.v.isEmpty == false)
        #expect(!session.frames.isEmpty)
        let result = try await session.command(vehicle: 1, words: ["ping"])
        #expect(result.ok)
        #expect(result.attempts >= 1)

        // The station goes away and comes back on the same port.
        station.stop()
        try await until(10, "reconnecting") {
            if case .reconnecting = session.connection { true } else { false }
        }
        station = try FakeStation(port: port)
        defer { station.stop() }
        let before = session.vehicles[1]?.stats.received ?? 0
        try await until(15, "reconnected") { session.connection == .connected }
        try await until(10, "new frames") { (session.vehicles[1]?.stats.received ?? 0) > before }
    }

    @Test @MainActor func nobodyThere() async throws {
        let session = StationSession(address: "127.0.0.1:1")
        session.start()
        try await until(10, "failure") {
            if case .failed = session.connection { true } else { false }
        }
    }
}
