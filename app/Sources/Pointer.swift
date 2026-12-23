// A round button that glides to where a click is about to happen, and presses.

import AppKit
import SwiftUI

final class PointerModel: ObservableObject {
    @Published var at = CGPoint(x: -100, y: -100)
    @Published var shown = false
    @Published var down = false
    @Published var ripple = 0
}

struct PointerView: View {
    @ObservedObject var model: PointerModel

    var body: some View {
        ZStack {
            Ripple().id(model.ripple).opacity(model.ripple == 0 ? 0 : 1)
            Circle()
                .fill(Look.night)
                .frame(width: 30, height: 30)
                .overlay(Circle().stroke(Look.flame, lineWidth: 2.5))
                .overlay(Circle().fill(Look.flame).frame(width: model.down ? 18 : 8, height: model.down ? 18 : 8))
                .shadow(color: Color.black.opacity(0.45), radius: 7, x: 0, y: 3)
                .scaleEffect(model.down ? 0.82 : 1)
        }
        .frame(width: 90, height: 90)
        .position(model.at)
        .opacity(model.shown ? 1 : 0)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .ignoresSafeArea()
    }
}

struct Ripple: View {
    @State private var out = false
    var body: some View {
        Circle().stroke(Look.flame, lineWidth: 2)
            .frame(width: 30, height: 30)
            .scaleEffect(out ? 2.6 : 1)
            .opacity(out ? 0 : 0.9)
            .onAppear { withAnimation(.easeOut(duration: 0.45)) { out = true } }
    }
}

/// Only shows where Halo Jump acts. It never takes clicks, and the engine never waits for it.
final class Pointer {
    static let shared = Pointer()
    private let model = PointerModel()
    private var panel: NSPanel?
    private var hideWork: DispatchWorkItem?

    /// x and y are global, measured from the top left of the main display.
    func go(x: Double, y: Double, press: Bool) {
        guard let main = NSScreen.screens.first else { return }
        let point = NSPoint(x: x, y: Double(main.frame.maxY) - y)
        guard let screen = NSScreen.screens.first(where: { NSMouseInRect(point, $0.frame, false) }) else { return }
        let still = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let p = panel ?? make()
        let moved = p.frame != screen.frame
        if moved { p.setFrame(screen.frame, display: true) }
        p.orderFrontRegardless()
        let local = CGPoint(x: point.x - screen.frame.minX, y: screen.frame.maxY - point.y)
        if !model.shown || moved || still {
            model.at = still ? local : CGPoint(x: local.x + 60, y: local.y + 60)
        }
        withAnimation(still ? nil : .spring(response: 0.26, dampingFraction: 0.82)) {
            model.shown = true
            model.at = local
        }
        if press {
            DispatchQueue.main.asyncAfter(deadline: .now() + (still ? 0 : 0.18)) {
                self.model.ripple += 1
                withAnimation(.easeOut(duration: 0.08)) { self.model.down = true }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                    withAnimation(.spring(response: 0.25, dampingFraction: 0.6)) { self.model.down = false }
                }
            }
        }
        hide(after: 2.5)
    }

    func hide(after seconds: Double = 0.5) {
        hideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self = self else { return }
            withAnimation(.easeOut(duration: 0.2)) { self.model.shown = false }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                if !self.model.shown { self.panel?.orderOut(nil) }
            }
        }
        hideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }

    private func make() -> NSPanel {
        let p = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        p.level = .statusBar
        p.backgroundColor = .clear
        p.isOpaque = false
        p.hasShadow = false
        p.ignoresMouseEvents = true
        p.hidesOnDeactivate = false
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        p.contentView = NSHostingView(rootView: PointerView(model: model))
        panel = p
        return p
    }
}
