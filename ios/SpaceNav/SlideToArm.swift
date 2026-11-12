// A slide-to-confirm control: drag the knob all the way to the right to
// trigger the action. Letting go early springs it back.

import SwiftUI

struct SlideToConfirm: View {
    let title: String
    var tint: Color = .red
    let action: () -> Void

    @State private var offset: CGFloat = 0
    @State private var fired = false
    private let knob: CGFloat = 56

    var body: some View {
        GeometryReader { geo in
            let travel = max(geo.size.width - knob - 8, 1)
            ZStack(alignment: .leading) {
                Capsule().fill(tint.opacity(0.15))
                Capsule().fill(tint.opacity(0.35)).frame(width: offset + knob + 8)
                Text(title)
                    .font(.headline)
                    .foregroundStyle(tint)
                    .frame(maxWidth: .infinity)
                    .opacity(1 - Double(offset / travel))
                Circle()
                    .fill(tint)
                    .overlay(Image(systemName: "chevron.right.2").font(.title3.bold()).foregroundStyle(.white))
                    .frame(width: knob, height: knob)
                    .padding(4)
                    .offset(x: offset)
                    .gesture(
                        DragGesture()
                            .onChanged { g in
                                guard !fired else { return }
                                offset = min(max(0, g.translation.width), travel)
                            }
                            .onEnded { _ in
                                if offset >= travel * 0.95 && !fired {
                                    fired = true
                                    UINotificationFeedbackGenerator().notificationOccurred(.warning)
                                    action()
                                }
                                withAnimation(.spring) { offset = 0 }
                                fired = false
                            }
                    )
            }
        }
        .frame(height: knob + 8)
        .accessibilityElement()
        .accessibilityLabel(title)
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { action() }
    }
}
