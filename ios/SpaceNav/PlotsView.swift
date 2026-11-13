// Live plots of the selected vehicle (Swift Charts), mirroring the desktop
// app's plots (app/panels/plots.py). One card per quantity, so every chart has
// one unit and one honest scale; altitude has one card per frame (above the
// pad, above sea level), each with both sensors. Cards without data are hidden. Dragging on
// any chart scrubs all of them to the same moment.

import Charts
import SwiftUI
import SpaceNavKit

struct PlotsView: View {
    let session: StationSession
    @Binding var vehicleId: Int?
    @AppStorage("plotWindow") private var window: PlotWindow = .five
    @State private var scrub: Date?

    enum PlotWindow: Int, CaseIterable, Identifiable {
        case one = 60, five = 300, fifteen = 900, all = 0
        var id: Int { rawValue }
        var label: String {
            switch self {
            case .one: "1 min"
            case .five: "5 min"
            case .fifteen: "15 min"
            case .all: "All"
            }
        }
    }

    /// One line on a chart: a series and how it's drawn.
    struct Line {
        let series: String       // VehicleModel.series name
        let label: String        // legend name; "" for a single-line card
        let color: Color
        var dashed = false
    }

    /// One plotted quantity: one card, one unit, one or more lines.
    struct Kind: Identifiable {
        let id: String
        let title: String
        let unit: String
        let digits: Int
        let lines: [Line]
        var guides: [(Double, String)] = []

        init(id: String, title: String, unit: String, digits: Int, color: Color, guides: [(Double, String)] = []) {
            self.init(id: id, title: title, unit: unit, digits: digits,
                      lines: [Line(series: id, label: "", color: color)], guides: guides)
        }

        init(id: String, title: String, unit: String, digits: Int, lines: [Line], guides: [(Double, String)] = []) {
            self.id = id; self.title = title; self.unit = unit; self.digits = digits
            self.lines = lines; self.guides = guides
        }
    }

    // GPS teal and baro blue in both altitude cards; baro dashed so they
    // differ without colour too.
    static let kinds: [Kind] = [
        Kind(id: "alt_agl", title: "Altitude above pad", unit: "m", digits: 1, lines: [
            Line(series: "baro_alt", label: "Baro", color: .blue, dashed: true),
            Line(series: "gps_agl", label: "GPS", color: .teal)]),
        Kind(id: "vel_z", title: "Vertical speed", unit: "m/s", digits: 1, color: .green),
        Kind(id: "accel", title: "Axial acceleration", unit: "g", digits: 2, color: .purple),
        Kind(id: "alt_msl", title: "Altitude above sea level", unit: "m", digits: 1, lines: [
            Line(series: "gps_alt", label: "GPS", color: .teal),
            Line(series: "baro_msl", label: "Baro + pad GPS", color: .blue, dashed: true)]),
        Kind(id: "margin", title: "Link margin", unit: "dB", digits: 1, color: .mint,
             guides: [(10, "comfortable"), (3, "marginal"), (0, "frames lost")]),
        Kind(id: "rssi", title: "Signal strength", unit: "dBm", digits: 0, color: .indigo),
        Kind(id: "battery", title: "Battery", unit: "V", digits: 2, color: .orange),
        Kind(id: "temperature", title: "Temperature", unit: "°C", digits: 0, color: .red),
    ]

    private var vid: Int? { vehicleId ?? session.vehicles.keys.min() }

    var body: some View {
        Group {
            if let id = vid, let v = session.vehicles[id] {
                let end = latestTime(v)
                let start = window == .all ? nil : end.map { $0 - Double(window.rawValue) }
                let cards = Self.kinds.filter { k in k.lines.contains { !(v.series[$0.series]?.isEmpty ?? true) } }
                ScrollView {
                    LazyVStack(spacing: 14) {
                        controls
                        ForEach(cards) { kind in
                            PlotCard(kind: kind, series: kind.lines.map { v.series[$0.series] ?? Series() },
                                     start: start, scrub: $scrub)
                        }
                        if cards.isEmpty {
                            ContentUnavailableView("Nothing to plot yet", systemImage: "chart.xyaxis.line")
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.bottom, 24)
                }
                .background(Color(.systemGroupedBackground))
            } else {
                ContentUnavailableView("No vehicle heard yet", systemImage: "chart.xyaxis.line",
                                       description: Text("Plots appear with the first frame from the rocket."))
            }
        }
        .navigationTitle(vid.map { "Plots · vehicle \($0)" } ?? "Plots")
    }

    private var controls: some View {
        VStack(spacing: 10) {
            if session.vehicles.count > 1 {
                Picker("Vehicle", selection: $vehicleId) {
                    ForEach(session.vehicles.keys.sorted(), id: \.self) { Text("Vehicle \($0)").tag(Int?.some($0)) }
                }
                .pickerStyle(.segmented)
            }
            Picker("Time window", selection: $window) {
                ForEach(PlotWindow.allCases) { Text($0.label).tag($0) }
            }
            .pickerStyle(.segmented)
            .sensoryFeedback(.selection, trigger: window)
            Text(scrub == nil ? "Drag on a chart to read values at a moment."
                              : "At \(scrub!.formatted(date: .omitted, time: .standard)) · lift your finger to return to live")
                .font(.caption).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .animation(nil, value: scrub)
        }
        .padding(.top, 8)
    }

    private func latestTime(_ v: VehicleModel) -> Double? {
        v.series.values.compactMap(\.t.last).max()
    }
}

/// One chart: title, the latest (or scrubbed) value large, then the line(s).
/// With several lines, a legend row gives each one's value.
struct PlotCard: View {
    let kind: PlotsView.Kind
    let series: [Series]         // one per kind.lines entry
    let start: Double?
    @Binding var scrub: Date?

    var body: some View {
        let points = series.map(visiblePoints)
        let shown = points.indices.map { scrubbedValue(points[$0]) ?? series[$0].v.last }
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Label(kind.title, systemImage: "circle.fill")
                    .labelStyle(TitleDotStyle(color: kind.lines[0].color))
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Text(shown[0].map { String(format: "%.\(kind.digits)f", $0) } ?? Fmt.dash)
                    .font(.title3.weight(.semibold).monospacedDigit())
                    .contentTransition(.numericText())
                Text(kind.unit).font(.subheadline).foregroundStyle(.secondary)
            }
            if kind.lines.count > 1 {
                HStack(spacing: 14) {
                    ForEach(kind.lines.indices, id: \.self) { i in
                        HStack(spacing: 5) {
                            LineSwatch(color: kind.lines[i].color, dashed: kind.lines[i].dashed)
                            Text(kind.lines[i].label)
                            Text(shown[i].map { String(format: "%.\(kind.digits)f", $0) } ?? Fmt.dash)
                                .monospacedDigit().foregroundStyle(.primary)
                        }
                    }
                }
                .font(.caption).foregroundStyle(.secondary)
            }
            Chart {
                ForEach(kind.guides, id: \.0) { value, label in
                    RuleMark(y: .value(label, value))
                        .foregroundStyle(.secondary.opacity(0.5))
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 4]))
                        .annotation(position: .top, alignment: .trailing, spacing: 2) {
                            Text(label).font(.caption2).foregroundStyle(.secondary)
                        }
                }
                ForEach(points.indices, id: \.self) { l in
                    let line = kind.lines[l]
                    ForEach(points[l].indices, id: \.self) { i in
                        LineMark(x: .value("Time", Date(timeIntervalSince1970: points[l][i].t)),
                                 y: .value(kind.title, points[l][i].v),
                                 series: .value("Line", line.series))
                            .foregroundStyle(line.color)
                            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round,
                                                   dash: line.dashed ? [5, 4] : []))
                    }
                }
                if let scrub {
                    RuleMark(x: .value("Selected", scrub))
                        .foregroundStyle(.secondary.opacity(0.6))
                        .lineStyle(StrokeStyle(lineWidth: 1))
                }
            }
            .chartXSelection(value: $scrub)
            .chartYScale(domain: .automatic(includesZero: false))
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                    AxisGridLine()
                    AxisValueLabel(format: .dateTime.hour().minute().second())
                }
            }
            .frame(height: 160)
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Color(.secondarySystemGroupedBackground)))
        .sensoryFeedback(.selection, trigger: scrub == nil)
    }

    /// The points inside the time window, reduced to at most ~600.
    private func visiblePoints(_ series: Series) -> [(t: Double, v: Double)] {
        let t = series.t, v = series.v
        var lo = 0
        if let start {
            var hi = t.count                       // binary search for the window start
            while lo < hi { let mid = (lo + hi) / 2; if t[mid] < start { lo = mid + 1 } else { hi = mid } }
        }
        return Decimate.minMax(t: t[lo...], v: v[lo...], buckets: 300)
    }

    private func scrubbedValue(_ points: [(t: Double, v: Double)]) -> Double? {
        guard let s = scrub?.timeIntervalSince1970, !points.isEmpty else { return nil }
        return points.min { abs($0.t - s) < abs($1.t - s) }?.v
    }
}

/// A short line sample for a legend entry: solid or dashed, like its line.
struct LineSwatch: View {
    let color: Color
    let dashed: Bool
    var body: some View {
        Path { p in p.move(to: CGPoint(x: 0, y: 1)); p.addLine(to: CGPoint(x: 14, y: 1)) }
            .stroke(color, style: StrokeStyle(lineWidth: 2, lineCap: .round, dash: dashed ? [4, 3] : []))
            .frame(width: 14, height: 2)
    }
}

/// A small coloured dot before a title, matching the line's colour.
struct TitleDotStyle: LabelStyle {
    let color: Color
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 6) {
            Circle().fill(color).frame(width: 8, height: 8)
            configuration.title
        }
    }
}
