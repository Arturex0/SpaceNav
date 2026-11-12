// Slide-to-confirm: drag the knob all the way across to trigger the action
// (right for ARM, back to the left for DISARM). Letting go early springs it
// back. While dragging, a rumble grows stronger and sharper the closer the
// knob gets to the end, with detent ticks every 10 %, so the hand feels how
// close it is to arming.

import CoreHaptics
import SwiftUI

struct SlideToConfirm: View {
    enum Direction { case right, left }

    let title: String
    var tint: Color = .red
    var direction: Direction = .right
    let action: () -> Void

    @State private var drag: CGFloat = 0
    @State private var dragging = false
    @State private var haptics = SlideHaptics()
    private let knob: CGFloat = 56

    var body: some View {
        GeometryReader { geo in
            let travel = max(geo.size.width - knob - 8, 1)
            let progress = min(drag / travel, 1)
            ZStack(alignment: direction == .right ? .leading : .trailing) {
                Capsule().fill(tint.opacity(0.12))
                Capsule()
                    .fill(tint.opacity(0.22 + 0.5 * progress))
                    .frame(width: drag + knob + 8)
                Text(title)
                    .font(.headline)
                    .foregroundStyle(tint)
                    .frame(maxWidth: .infinity)
                    .padding(direction == .right ? .leading : .trailing, knob * 0.6)
                    .opacity(1 - progress * 1.5)
                knobView(progress: progress)
                    .padding(4)
                    .offset(x: direction == .right ? drag : -drag)
                    .gesture(
                        DragGesture(minimumDistance: 0)
                            .onChanged { g in
                                if !dragging {
                                    dragging = true
                                    haptics.begin()
                                }
                                let raw = direction == .right ? g.translation.width : -g.translation.width
                                drag = min(max(0, raw), travel)
                                haptics.update(Double(drag / travel))
                            }
                            .onEnded { _ in
                                dragging = false
                                if drag >= travel * 0.95 {
                                    haptics.complete()
                                    action()
                                } else {
                                    haptics.cancel()
                                }
                                withAnimation(.spring(response: 0.4, dampingFraction: 0.65)) { drag = 0 }
                            }
                    )
            }
        }
        .frame(height: knob + 8)
        .onDisappear { haptics.cancel(silently: true) }
        .accessibilityElement()
        .accessibilityLabel(title)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { action() }
    }

    private func knobView(progress: CGFloat) -> some View {
        Circle()
            .fill(tint)
            .overlay {
                Image(systemName: direction == .right ? "chevron.right.2" : "chevron.left.2")
                    .font(.title3.bold())
                    .foregroundStyle(.white)
                    // At rest the chevrons nudge in the direction to slide.
                    .phaseAnimator(dragging ? [0] : [0, 1]) { content, phase in
                        content.offset(x: phase * (direction == .right ? 4 : -4))
                    } animation: { _ in .easeInOut(duration: 0.7) }
            }
            .frame(width: knob, height: knob)
            .scaleEffect(1 + 0.1 * progress)
            .shadow(color: tint.opacity(0.6 * progress), radius: 14 * progress)
    }
}

/// The haptics of a slide: a continuous rumble whose intensity and
/// sharpness rise with progress (Core Haptics), plus impact detents every
/// 10 % that also get stronger (these alone on devices without Core Haptics).
@MainActor
final class SlideHaptics {
    private var engine: CHHapticEngine?
    private var player: CHHapticAdvancedPatternPlayer?
    private let supported = CHHapticEngine.capabilitiesForHardware().supportsHaptics
    private var lastDetent = 0

    func begin() {
        lastDetent = 0
        Haptics.tap()
        guard supported else { return }
        do {
            if engine == nil {
                let e = try CHHapticEngine()
                e.isAutoShutdownEnabled = true
                e.resetHandler = { [weak self] in
                    Task { @MainActor in self?.player = nil }
                }
                engine = e
            }
            try engine?.start()
            let rumble = CHHapticEvent(eventType: .hapticContinuous, parameters: [
                CHHapticEventParameter(parameterID: .hapticIntensity, value: 1),
                CHHapticEventParameter(parameterID: .hapticSharpness, value: 0.4),
            ], relativeTime: 0, duration: 30)
            player = try engine?.makeAdvancedPlayer(with: CHHapticPattern(events: [rumble], parameters: []))
            try player?.start(atTime: CHHapticTimeImmediate)
            update(0)
        } catch {
            player = nil
        }
    }

    func update(_ progress: Double) {
        let p = min(max(progress, 0), 1)
        if let player {
            // Quiet at the start, strong near the end: intensity rises with p².
            try? player.sendParameters([
                CHHapticDynamicParameter(parameterID: .hapticIntensityControl, value: Float(0.05 + 0.95 * p * p), relativeTime: 0),
                CHHapticDynamicParameter(parameterID: .hapticSharpnessControl, value: Float(-0.35 + 0.75 * p), relativeTime: 0),
            ], atTime: CHHapticTimeImmediate)
        }
        let detent = Int(p * 10)
        if detent > lastDetent {
            let style: UIImpactFeedbackGenerator.FeedbackStyle = p > 0.8 ? .heavy : p > 0.5 ? .medium : .light
            UIImpactFeedbackGenerator(style: style).impactOccurred(intensity: 0.35 + 0.65 * p)
        }
        lastDetent = detent
    }

    /// Reached the end: the rumble stops with one hard thump.
    func complete() {
        stop()
        UIImpactFeedbackGenerator(style: .rigid).impactOccurred(intensity: 1)
    }

    /// Let go early: the rumble stops with a soft bump (none if `silently`).
    func cancel(silently: Bool = false) {
        stop()
        if !silently { UIImpactFeedbackGenerator(style: .soft).impactOccurred(intensity: 0.6) }
    }

    private func stop() {
        try? player?.stop(atTime: CHHapticTimeImmediate)
        player = nil
    }
}
