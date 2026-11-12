// Finds ground stations by Bonjour: the Pi announces `_spacenav._tcp` on
// port 8765 (ground/deploy/spacenav-station.avahi).

import Foundation
import Network
import Observation

@MainActor @Observable
final class StationBrowser {
    private(set) var stations: [String] = []
    /// Why nothing can be found (e.g. Local Network permission denied).
    private(set) var problem: String?
    private var browser: NWBrowser?

    func start() {
        guard browser == nil else { return }
        let b = NWBrowser(for: .bonjour(type: "_spacenav._tcp", domain: nil), using: .tcp)
        b.browseResultsChangedHandler = { [weak self] results, _ in
            let names = results.compactMap { r -> String? in
                if case let .service(name, _, _, _) = r.endpoint { return name }
                return nil
            }.sorted()
            Task { @MainActor in self?.stations = names }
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
}
