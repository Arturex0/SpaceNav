// SpaceNav for iPhone: connect to a ground station, then watch the
// vehicle, the station and the frame/event log. All logic is in
// SpaceNavKit (StationSession); these files are only screens.

import SwiftUI
import SpaceNavKit

@main
struct SpaceNavApp: App {
    var body: some Scene {
        WindowGroup {
            RootView()
        }
    }
}

struct RootView: View {
    @State private var session: StationSession?

    var body: some View {
        if let session {
            MainView(session: session) {
                session.stop()
                self.session = nil
            }
        } else {
            ConnectView { address in
                let s = StationSession(address: address)
                s.start()
                session = s
            }
        }
    }
}

/// The connected app: one tab per area, with the connection state on top.
struct MainView: View {
    let session: StationSession
    let disconnect: () -> Void
    @State private var vehicleId: Int?
    @State private var toaster = Toaster()
    @SceneStorage("tab") private var tab: AppTab = .vehicle

    var body: some View {
        if case let .failed(reason) = session.connection {
            ConnectionFailedView(address: session.address, reason: reason, retry: session.start, back: disconnect)
        } else {
            TabView(selection: $tab) {
                NavigationStack {
                    VehicleView(session: session, vehicleId: $vehicleId, show: { tab = $0 })
                        .toolbar { toolbar }
                }
                .tabItem { Label("Vehicle", systemImage: "location.north.circle") }
                .tag(AppTab.vehicle)
                NavigationStack {
                    PlotsView(session: session, vehicleId: $vehicleId)
                        .toolbar { toolbar }
                }
                .tabItem { Label("Plots", systemImage: "chart.xyaxis.line") }
                .tag(AppTab.plots)
                NavigationStack {
                    RecoveryMapView(session: session, vehicleId: $vehicleId)
                        .toolbar { toolbar }
                }
                .tabItem { Label("Map", systemImage: "map") }
                .tag(AppTab.map)
                NavigationStack {
                    ControlView(session: session, vehicleId: $vehicleId)
                        .toolbar { toolbar }
                }
                .tabItem { Label("Control", systemImage: "paperplane") }
                .tag(AppTab.control)
                NavigationStack {
                    StationView(session: session, vehicleId: vehicleId)
                        .toolbar { toolbar }
                }
                .tabItem { Label("Station", systemImage: "antenna.radiowaves.left.and.right") }
                .tag(AppTab.station)
            }
            .sensoryFeedback(.selection, trigger: tab)
            .safeAreaInset(edge: .top, spacing: 0) { ConnectionBanner(session: session) }
            .sheet(isPresented: $showSettings) { AppSettingsView() }
            .toasts(toaster)
            .environment(toaster)
            // A flight is watched with the phone in hand: don't let it lock.
            .onAppear { UIApplication.shared.isIdleTimerDisabled = true }
            .onDisappear { UIApplication.shared.isIdleTimerDisabled = false }
        }
    }

    @State private var showSettings = false

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        ToolbarItem(placement: .topBarLeading) {
            Button { showSettings = true } label: { Image(systemName: "gearshape") }
                .accessibilityLabel("App settings")
        }
        ToolbarItem(placement: .topBarTrailing) {
            Button("Disconnect", role: .destructive) {
                Haptics.tap()
                disconnect()
            }
        }
    }
}

enum AppTab: String, Hashable {
    case vehicle, plots, map, control, station
}

/// Shown only when something needs attention: connecting, reconnecting, watch only.
struct ConnectionBanner: View {
    let session: StationSession

    var body: some View {
        let (text, color): (String?, Color) = switch session.connection {
        case .connecting: ("Connecting to \(session.address)…", .orange)
        case let .reconnecting(why): ("Reconnecting - \(why)", .red)
        case .connected where !session.historyLoaded:
            ("Catching up on the station's history… \(session.recordsReceived.formatted()) records", .blue)
        case .connected where !session.mayCommand: ("Watch only - join SpaceNav-GS to send commands", .gray)
        default: (nil, .clear)
        }
        if let text {
            Text(text)
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.white)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 6)
                .background(color)
        }
    }
}

struct ConnectionFailedView: View {
    let address: String
    let reason: String
    let retry: () -> Void
    let back: () -> Void

    var body: some View {
        ContentUnavailableView {
            Label("Can't reach the station", systemImage: "wifi.exclamationmark")
        } description: {
            Text("\(address): \(reason)\n\nIs this phone on the station's Wi-Fi (SpaceNav-GS), and is Local Network access allowed for SpaceNav in Settings?")
        } actions: {
            Button("Try again", action: retry).buttonStyle(.borderedProminent)
            Button("Back", action: back)
        }
    }
}
