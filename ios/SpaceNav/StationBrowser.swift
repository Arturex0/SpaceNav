// Finds ground stations by Bonjour: the Pi announces `_spacenav._tcp` on
// port 8765 (ground/deploy/spacenav-station.avahi). A found service is
// resolved to an address the WebSocket client can use.

import Foundation
import Network
import Observation

@MainActor @Observable
final class StationBrowser {
    struct Found: Identifiable, Hashable {
        let name: String
        let endpoint: NWEndpoint
        var id: String { name }
    }

    private(set) var stations: [Found] = []
    /// Why nothing can be found (e.g. Local Network permission denied).
    private(set) var problem: String?
    private var browser: NWBrowser?

    func start() {
        guard browser == nil else { return }
        let b = NWBrowser(for: .bonjour(type: "_spacenav._tcp", domain: nil), using: .tcp)
        b.browseResultsChangedHandler = { [weak self] results, _ in
            let found = results.compactMap { r -> Found? in
                if case let .service(name, _, _, _) = r.endpoint { return Found(name: name, endpoint: r.endpoint) }
                return nil
            }.sorted { $0.name < $1.name }
            Task { @MainActor in self?.stations = found }
        }
        b.stateUpdateHandler = { [weak self] state in
            let text: String? = switch state {
            case let .waiting(err): err.debugDescription.contains("-65570")
                ? "Local Network access is off: Settings → Privacy & Security → Local Network → SpaceNav"
                : "Waiting for the network (\(err.localizedDescription))"
            case let .failed(err): "Can't search: \(err.localizedDescription)"
            default: nil
            }
            Task { @MainActor in self?.problem = text }
        }
        b.start(queue: .main)
        browser = b
    }

    func stop() {
        browser?.cancel()
        browser = nil
    }

    /// The service's address as "host:port", by opening (and closing) a TCP
    /// connection to it. nil if it can't be reached within a few seconds.
    nonisolated static func resolve(_ endpoint: NWEndpoint) async -> String? {
        let conn = NWConnection(to: endpoint, using: .tcp)
        let result: String? = await withCheckedContinuation { cont in
            let once = OnceFlag()
            conn.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    var text: String?
                    if case let .hostPort(host, port)? = conn.currentPath?.remoteEndpoint {
                        var h = "\(host)"
                        if let pct = h.firstIndex(of: "%") { h = String(h[..<pct]) }   // drop IPv6 scope
                        text = h.contains(":") ? "[\(h)]:\(port)" : "\(h):\(port)"
                    }
                    if once.claim() { cont.resume(returning: text) }
                case .failed, .cancelled:
                    if once.claim() { cont.resume(returning: nil) }
                default:
                    break
                }
            }
            conn.start(queue: .global())
            DispatchQueue.global().asyncAfter(deadline: .now() + 5) {
                if once.claim() { cont.resume(returning: nil) }
            }
        }
        conn.cancel()
        return result
    }
}

/// True for the first caller only (resumes a continuation exactly once).
private final class OnceFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false
    func claim() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if done { return false }
        done = true
        return true
    }
}
