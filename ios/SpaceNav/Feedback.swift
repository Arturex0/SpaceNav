// How the app answers a touch: haptics, a press animation for every button,
// and a toast that says how each action went (sending… → OK / failed, why).

import SwiftUI
import SpaceNavKit

// MARK: - Haptics

@MainActor
enum Haptics {
    /// A finger touched a button.
    static func tap() { UIImpactFeedbackGenerator(style: .light).impactOccurred(intensity: 0.7) }
    /// A value was stepped or picked.
    static func select() { UISelectionFeedbackGenerator().selectionChanged() }
    static func success() { UINotificationFeedbackGenerator().notificationOccurred(.success) }
    static func failure() { UINotificationFeedbackGenerator().notificationOccurred(.error) }
    static func warning() { UINotificationFeedbackGenerator().notificationOccurred(.warning) }
}

// MARK: - Button styles

/// Shrinks and dims while pressed, with a light tap the moment it's touched.
struct PressableStyle: ButtonStyle {
    var scale: CGFloat = 0.94

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? scale : 1)
            .opacity(configuration.isPressed ? 0.75 : 1)
            .animation(.spring(response: 0.25, dampingFraction: 0.6), value: configuration.isPressed)
            .onChange(of: configuration.isPressed) { _, pressed in
                if pressed { Haptics.tap() }
            }
    }
}

/// A full-width action row in a list: icon, title, and a spinner while it runs.
struct ActionRow: View {
    let title: String
    let icon: String
    var role: ButtonRole?
    var busy = false
    let action: () -> Void

    var body: some View {
        Button(role: role, action: action) {
            HStack {
                Label(title, systemImage: icon)
                Spacer()
                if busy { ProgressView() }
            }
            .foregroundStyle(role == .destructive ? Color.red : Color.accentColor)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressableStyle(scale: 0.97))
        .disabled(busy)
    }
}

// MARK: - Toasts

/// One message at a time near the bottom of the screen. An action shows
/// "sending…" while it runs, then OK or the reason it failed.
@MainActor @Observable
final class Toaster {
    struct Toast: Identifiable, Equatable {
        enum Kind { case pending, success, failure, info }
        let id: UUID
        var kind: Kind
        var title: String
        var message: String
    }

    private(set) var current: Toast?
    /// Extra room to keep clear above the tab bar (the map's recovery card).
    var bottomInset: CGFloat = 0

    func show(_ kind: Toast.Kind, _ title: String, _ message: String, id: UUID = UUID()) {
        let toast = Toast(id: id, kind: kind, title: title, message: message)
        withAnimation(.spring(response: 0.4, dampingFraction: 0.8)) { current = toast }
        switch kind {
        case .success: Haptics.success()
        case .failure: Haptics.failure()
        case .info: Haptics.warning()
        case .pending: break
        }
        guard kind != .pending else { return }
        let seconds: Double = kind == .failure ? 4.5 : 2.5
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            if current?.id == id { dismiss() }
        }
    }

    func dismiss() {
        withAnimation(.easeOut(duration: 0.25)) { current = nil }
    }

    /// Runs an action with a toast: `pending` while it runs, then the outcome
    /// (`success` replaces the log's own "done" text when given).
    @discardableResult
    func run(_ title: String, pending: String = "Sending…", success: String? = nil,
             _ work: () async -> CommandLogEntry) async -> CommandLogEntry {
        let id = UUID()
        show(.pending, title, pending, id: id)
        let entry = await work()
        let ok = entry.ok == true
        let text = ok ? (success ?? entry.outcome ?? "Done") : (entry.outcome ?? "Failed")
        show(ok ? .success : .failure, title, text, id: id)
        return entry
    }
}

struct ToastView: View {
    let toast: Toaster.Toast
    let dismiss: () -> Void

    var body: some View {
        HStack(spacing: 12) {
            Group {
                switch toast.kind {
                case .pending: ProgressView()
                case .success: Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                case .failure: Image(systemName: "xmark.octagon.fill").foregroundStyle(.red)
                case .info: Image(systemName: "info.circle.fill").foregroundStyle(.orange)
                }
            }
            .font(.title2)
            .frame(width: 28)
            .contentTransition(.symbolEffect(.replace))
            VStack(alignment: .leading, spacing: 2) {
                Text(toast.title).font(.subheadline.weight(.semibold))
                Text(toast.message).font(.footnote).foregroundStyle(.secondary).lineLimit(3)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous).strokeBorder(borderColor.opacity(0.35), lineWidth: 1))
        .shadow(color: .black.opacity(0.15), radius: 16, y: 6)
        .padding(.horizontal, 16)
        .onTapGesture(perform: dismiss)
        .gesture(DragGesture(minimumDistance: 10).onEnded { if $0.translation.height > 20 { dismiss() } })
        .accessibilityElement(children: .combine)
    }

    private var borderColor: Color {
        switch toast.kind {
        case .pending: .secondary
        case .success: .green
        case .failure: .red
        case .info: .orange
        }
    }
}

extension View {
    /// Shows the toaster's current toast above the tab bar.
    func toasts(_ toaster: Toaster) -> some View {
        overlay(alignment: .bottom) {
            if let t = toaster.current {
                ToastView(toast: t, dismiss: toaster.dismiss)
                    .id(t.id)
                    .padding(.bottom, 92 + toaster.bottomInset)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
    }
}
