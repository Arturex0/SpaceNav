// The last frames and flight events received, newest first.

import SwiftUI
import SpaceNavKit

struct LogView: View {
    let session: StationSession
    @State private var showEvents = false

    var body: some View {
        List {
            if showEvents {
                if session.events.isEmpty {
                    Text("No events yet").foregroundStyle(.secondary)
                }
                ForEach(session.events.reversed()) { e in
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(time(e.t))  vehicle \(e.vehicle)  \(e.name)").font(.subheadline.weight(.semibold))
                        Text(e.text).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            } else {
                ForEach(session.frames.reversed()) { f in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(f.type.uppercased()).font(.subheadline.weight(.semibold))
                            Text(verbatim: "v\(f.vehicle) #\(f.seq)").font(.subheadline.monospacedDigit())
                            if f.duplicate { Text("dup").font(.caption).foregroundStyle(.orange) }
                            Spacer()
                            Text("\(f.rssi) dBm  \(String(format: "%.1f", f.snr)) dB")
                                .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                        }
                        Text("\(time(f.t))  \(f.summary)").font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .listStyle(.plain)
        .navigationTitle(showEvents ? "Events" : "Frames")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .principal) {
                Picker("Show", selection: $showEvents) {
                    Text("Frames").tag(false)
                    Text("Events").tag(true)
                }
                .pickerStyle(.segmented)
                .frame(width: 200)
            }
        }
    }

    private func time(_ t: Double) -> String {
        Date(timeIntervalSince1970: t).formatted(date: .omitted, time: .standard)
    }
}
