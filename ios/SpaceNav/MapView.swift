// The map and recovery: the vehicle's track and position, the station, and
// this phone, with a recovery card that points from the phone to the rocket.
// The arrow and distance need only GPS (no map tiles), so they work in the
// field without internet.

import CoreLocation
import MapKit
import SwiftUI
import SpaceNavKit

struct RecoveryMapView: View {
    let session: StationSession
    @Binding var vehicleId: Int?
    @Environment(Toaster.self) private var toaster
    @State private var camera: MapCameraPosition = .automatic
    @State private var follow = false
    @State private var satellite = false
    @State private var me = LocationTracker()
    @State private var busy: Set<String> = []
    @State private var framed = false
    @Namespace private var mapScope
    /// Room the recovery card takes at the bottom, kept clear when framing.
    private let cardRoom: CGFloat = 200

    private var vid: Int? { vehicleId ?? session.vehicles.keys.min() }
    private var vehicle: VehicleModel? { vid.flatMap { session.vehicles[$0] } }

    var body: some View {
        ZStack(alignment: .bottom) {
            map
            RecoveryCard(session: session, vehicleId: vid, vehicle: vehicle, me: me, busy: busy,
                         buzzer: buzzer, center: centerOnAll)
                .padding(.horizontal, 12)
                .padding(.bottom, 8)
        }
        .overlay(alignment: .topTrailing) { mapButtons.padding(.trailing, 12).padding(.top, 8) }
        .navigationTitle(vid.map { "Map · vehicle \($0)" } ?? "Map")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            toaster.bottomInset = cardRoom
            me.start()
            if !framed { fitAll(animated: false) }
        }
        .onDisappear {
            toaster.bottomInset = 0
            me.stop()
        }
        .onChange(of: me.location != nil) { _, has in
            // Once this phone's position is known, frame it with the rocket (only once).
            if has && !framed { fitAll(animated: true) }
        }
        .onChange(of: vehicle?.position) { _, p in
            if follow, let p { withAnimation(.easeInOut(duration: 0.6)) { camera = .camera(cameraOn(p)) } }
        }
        .mapScope(mapScope)
    }

    private var map: some View {
        Map(position: $camera, scope: mapScope) {
            if let v = vehicle, v.track.count > 1 {
                MapPolyline(coordinates: trackCoordinates(v))
                    .stroke(.orange, style: StrokeStyle(lineWidth: 3, lineCap: .round, lineJoin: .round))
            }
            if let s = session.stationPosition {
                Annotation("Station", coordinate: CLLocationCoordinate2D(latitude: s.lat, longitude: s.lon)) {
                    MapBadge(icon: "antenna.radiowaves.left.and.right", color: .blue)
                }
            }
            if let v = vehicle, let p = v.position, let id = vid {
                Annotation("Vehicle \(id)", coordinate: CLLocationCoordinate2D(latitude: p.lat, longitude: p.lon)) {
                    MapBadge(icon: "location.north.fill", color: stateColor(v.state), pulse: true)
                }
            }
            UserAnnotation()
        }
        .mapStyle(satellite ? .hybrid(elevation: .realistic) : .standard(elevation: .realistic))
        .safeAreaPadding(.bottom, cardRoom)
        .mapControls {
            MapCompass(scope: mapScope)
            MapScaleView(scope: mapScope)
        }
        .onMapCameraChange { ctx in
            // A pan or zoom by hand stops following.
            if follow, let p = vehicle?.position,
               Geo.distance(lat1: ctx.region.center.latitude, lon1: ctx.region.center.longitude, lat2: p.lat, lon2: p.lon) > 200 {
                follow = false
            }
        }
    }

    private var mapButtons: some View {
        VStack(spacing: 0) {
            MapUserLocationButton(scope: mapScope)
                .buttonBorderShape(.circle)
            Divider().frame(width: 30)
            mapButton("scope", active: follow, label: "Follow the rocket") {
                follow.toggle()
                if follow, let p = vehicle?.position { withAnimation { camera = .camera(cameraOn(p)) } }
            }
            Divider().frame(width: 30)
            mapButton(satellite ? "map" : "globe.americas", active: false, label: satellite ? "Map" : "Satellite") {
                satellite.toggle()
            }
        }
        .padding(4)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }

    private func mapButton(_ icon: String, active: Bool, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon)
                .font(.body.weight(.semibold))
                .foregroundStyle(active ? Color.white : Color.accentColor)
                .frame(width: 40, height: 40)
                .background(Circle().fill(active ? Color.accentColor : Color.clear))
        }
        .buttonStyle(PressableStyle())
        .accessibilityLabel(label)
    }

    private func trackCoordinates(_ v: VehicleModel) -> [CLLocationCoordinate2D] {
        // Thin very long tracks: the map needs shape, not every fix.
        let step = max(1, v.track.count / 2000)
        var out = stride(from: 0, to: v.track.count, by: step).map {
            CLLocationCoordinate2D(latitude: v.track[$0].lat, longitude: v.track[$0].lon)
        }
        if let last = v.track.last { out.append(CLLocationCoordinate2D(latitude: last.lat, longitude: last.lon)) }
        return out
    }

    private func cameraOn(_ p: TrackPoint) -> MapCamera {
        MapCamera(centerCoordinate: CLLocationCoordinate2D(latitude: p.lat, longitude: p.lon), distance: 1500)
    }

    private func centerOnAll() {
        follow = false
        fitAll(animated: true)
    }

    /// Frames the launch point, the rocket, the station and this phone.
    private func fitAll(animated: Bool) {
        var points: [CLLocationCoordinate2D] = []
        if let v = vehicle, !v.track.isEmpty {
            // The whole track's bounding box (launch, landing and everything between).
            let lats = v.track.map(\.lat), lons = v.track.map(\.lon)
            points.append(CLLocationCoordinate2D(latitude: lats.min()!, longitude: lons.min()!))
            points.append(CLLocationCoordinate2D(latitude: lats.max()!, longitude: lons.max()!))
        }
        if let s = session.stationPosition { points.append(CLLocationCoordinate2D(latitude: s.lat, longitude: s.lon)) }
        if let m = me.location?.coordinate { points.append(m) }
        guard let first = points.first else { return }
        framed = me.location != nil && vehicle?.position != nil
        var rect = MKMapRect(origin: MKMapPoint(first), size: MKMapSize(width: 0, height: 0))
        for c in points.dropFirst() {
            rect = rect.union(MKMapRect(origin: MKMapPoint(c), size: MKMapSize(width: 0, height: 0)))
        }
        // Some margin around everything; at least ~300 m across.
        let pad = max(rect.width, rect.height) * 0.2 + 300 * MKMapPointsPerMeterAtLatitude(first.latitude)
        rect = rect.insetBy(dx: -pad, dy: -pad)
        if animated {
            withAnimation(.easeInOut(duration: 0.7)) { camera = .rect(rect) }
        } else {
            camera = .rect(rect)
        }
    }

    private func buzzer(_ on: Bool) {
        guard let id = vid else { return }
        let label = on ? "Buzzer on" : "Buzzer off"
        busy.insert(label)
        Task {
            await toaster.run(label, pending: "Sending to vehicle \(id)…",
                              success: on ? "Vehicle \(id) is beeping - follow the sound" : "Vehicle \(id) is quiet") {
                await session.run(vehicle: id, words: ["locate", on ? "on" : "off"])
            }
            busy.remove(label)
        }
    }
}

/// The card at the bottom of the map: where the rocket is from here.
struct RecoveryCard: View {
    let session: StationSession
    let vehicleId: Int?
    let vehicle: VehicleModel?
    let me: LocationTracker
    let busy: Set<String>
    let buzzer: (Bool) -> Void
    let center: () -> Void

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { ctx in
            content(now: ctx.date.timeIntervalSince1970)
        }
        .padding(16)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
        .shadow(color: .black.opacity(0.12), radius: 18, y: 6)
    }

    @ViewBuilder
    private func content(now: Double) -> some View {
        if let id = vehicleId, let v = vehicle, let p = v.position {
            let fixAge = now - p.t
            VStack(spacing: 14) {
                HStack(spacing: 16) {
                    arrow(to: p)
                    VStack(alignment: .leading, spacing: 3) {
                        if let here = me.location {
                            let d = Geo.distance(lat1: here.coordinate.latitude, lon1: here.coordinate.longitude, lat2: p.lat, lon2: p.lon)
                            let b = Geo.bearing(lat1: here.coordinate.latitude, lon1: here.coordinate.longitude, lat2: p.lat, lon2: p.lon)
                            Text(Geo.formatDistance(d))
                                .font(.system(size: 34, weight: .bold, design: .rounded).monospacedDigit())
                                .contentTransition(.numericText())
                            Text("\(Geo.compassPoint(b)) · \(Int(b.rounded()))° from you")
                                .font(.subheadline.weight(.medium))
                        } else {
                            Text("Vehicle \(id)").font(.title2.weight(.bold))
                            Text(me.problem ?? "Finding this phone's position…")
                                .font(.subheadline).foregroundStyle(.secondary)
                        }
                        Text(details(v, p, fixAge: fixAge))
                            .font(.footnote)
                            .foregroundStyle(fixAge > 30 ? Color.orange : Color.secondary)
                    }
                    Spacer(minLength: 0)
                }
                HStack(spacing: 10) {
                    CommandTile(label: "Buzzer on", icon: "bell.and.waves.left.and.right",
                                busy: busy.contains("Buzzer on"), wide: true) { buzzer(true) }
                    CommandTile(label: "Buzzer off", icon: "bell.slash",
                                busy: busy.contains("Buzzer off"), wide: true) { buzzer(false) }
                    CommandTile(label: "Fit", icon: "arrow.up.left.and.arrow.down.right", tint: .secondary, wide: true, action: center)
                        .frame(maxWidth: 76)
                }
                .disabled(!session.mayCommand)
            }
        } else if let id = vehicleId, vehicle != nil {
            Label("No GPS fix from vehicle \(id) yet. Its position appears here once it has one.", systemImage: "location.slash")
                .font(.subheadline).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            Label("No vehicle heard yet.", systemImage: "dot.radiowaves.left.and.right")
                .font(.subheadline).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// An arrow pointing from this phone to the rocket, turning as the phone
    /// turns (true heading). Without a heading it points on a north-up dial.
    private func arrow(to p: TrackPoint) -> some View {
        let bearing = me.location.map {
            Geo.bearing(lat1: $0.coordinate.latitude, lon1: $0.coordinate.longitude, lat2: p.lat, lon2: p.lon)
        }
        let heading = me.heading
        let angle = (bearing ?? 0) - (heading ?? 0)
        return ZStack {
            Circle().fill(Color.accentColor.opacity(0.12))
            Circle().strokeBorder(Color.accentColor.opacity(0.25), lineWidth: 1)
            if heading == nil {
                Text("N").font(.caption2.weight(.bold)).foregroundStyle(.secondary).offset(y: -30)
            }
            Image(systemName: "location.north.fill")
                .font(.system(size: 34, weight: .bold))
                .foregroundStyle(bearing == nil ? Color.secondary : Color.accentColor)
                .rotationEffect(.degrees(angle))
                .animation(.interpolatingSpring(stiffness: 120, damping: 16), value: angle)
        }
        .frame(width: 84, height: 84)
        .accessibilityLabel(bearing.map { "Rocket bearing \(Int($0)) degrees" } ?? "Rocket direction unknown")
    }

    private func details(_ v: VehicleModel, _ p: TrackPoint, fixAge: Double) -> String {
        var parts: [String] = []
        if let s = v.state { parts.append(Fmt.stateName(s)) }
        if let alt = p.alt { parts.append(String(format: "%.0f m MSL", alt)) }
        parts.append("fix \(Fmt.age(max(0, fixAge)))")
        return parts.joined(separator: " · ")
    }
}

/// A round map marker.
struct MapBadge: View {
    let icon: String
    let color: Color
    var pulse = false
    @State private var on = false

    var body: some View {
        ZStack {
            if pulse {
                Circle().fill(color.opacity(0.25)).frame(width: 46, height: 46)
                    .scaleEffect(on ? 1.3 : 0.8).opacity(on ? 0 : 1)
                    .animation(.easeOut(duration: 1.6).repeatForever(autoreverses: false), value: on)
            }
            Circle().fill(color).frame(width: 32, height: 32)
                .overlay(Image(systemName: icon).font(.system(size: 15, weight: .bold)).foregroundStyle(.white))
                .shadow(color: .black.opacity(0.25), radius: 4, y: 2)
        }
        .onAppear { on = true }
    }
}

/// This phone's position and compass heading, while the map is on screen.
@MainActor @Observable
final class LocationTracker: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private(set) var location: CLLocation?
    /// Degrees from true north the phone's top points to (nil without a compass reading).
    private(set) var heading: Double?
    /// ± degrees, when known.
    private(set) var headingAccuracy: Double?
    private(set) var problem: String?

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyBest
        manager.headingFilter = 2
    }

    func start() {
        switch manager.authorizationStatus {
        case .notDetermined: manager.requestWhenInUseAuthorization()
        case .denied, .restricted: problem = "Location is off for SpaceNav: Settings → Privacy & Security → Location Services."
        default: break
        }
        manager.startUpdatingLocation()
        if CLLocationManager.headingAvailable() { manager.startUpdatingHeading() }
    }

    func stop() {
        manager.stopUpdatingLocation()
        manager.stopUpdatingHeading()
    }

    nonisolated func locationManagerDidChangeAuthorization(_ m: CLLocationManager) {
        let status = m.authorizationStatus
        Task { @MainActor in
            switch status {
            case .denied, .restricted: problem = "Location is off for SpaceNav: Settings → Privacy & Security → Location Services."
            case .authorizedAlways, .authorizedWhenInUse: problem = nil; manager.startUpdatingLocation()
            default: break
            }
        }
    }

    nonisolated func locationManager(_ m: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let last = locations.last else { return }
        Task { @MainActor in location = last }
    }

    nonisolated func locationManager(_ m: CLLocationManager, didUpdateHeading h: CLHeading) {
        let value = h.trueHeading >= 0 ? h.trueHeading : h.magneticHeading
        let accuracy = h.headingAccuracy
        let valid = accuracy >= 0
        Task { @MainActor in
            headingAccuracy = valid ? accuracy : nil
            guard valid else { heading = nil; return }
            // Keep the angle continuous (359° → 1° turns 2°, not −358°).
            if let old = heading {
                var delta = value - old.truncatingRemainder(dividingBy: 360)
                if delta > 180 { delta -= 360 }
                if delta < -180 { delta += 360 }
                heading = old + delta
            } else {
                heading = value
            }
        }
    }

    nonisolated func locationManager(_ m: CLLocationManager, didFailWithError error: Error) {}
}

/// The colour the app uses for a flight state: orange armed, red in flight, green recovered.
func stateColor(_ s: Int?) -> Color {
    switch s {
    case Radio.FlightState.ARMED.rawValue: .orange
    case Radio.FlightState.ASCENT.rawValue, Radio.FlightState.DESCENT.rawValue: .red
    case Radio.FlightState.RECOVERY.rawValue: .green
    default: .accentColor
    }
}
