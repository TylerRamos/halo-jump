// The floating card. It never takes focus from the app being worked in.

import AppKit
import SwiftUI

final class HUDPanel: NSPanel {
    override var canBecomeKey: Bool { true }  // so its buttons work; .nonactivatingPanel keeps your app in front
}

struct HUDView: View {
    @ObservedObject var state: AppState
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                if state.typing {
                    TextField(state.running ? "Add something, or change it" : "Ask for something",
                              text: $state.input)
                        .textFieldStyle(.plain)
                        .font(.system(size: 15))
                        .foregroundColor(Look.text)
                        .focused($focused)
                        .onSubmit { state.submit(state.input) }
                        .onExitCommand { HUD.shared.closeTypeBox() }
                        .onAppear { focused = true }
                } else {
                    Text(title)
                        .font(.system(size: 14, weight: .medium))
                        .foregroundColor(Look.text)
                        .lineLimit(2)
                }
                Spacer(minLength: 0)
                if state.running && !state.showsHearing && state.confirm == nil {
                    Button("Stop") { state.stop() }.buttonStyle(FlatButton())
                } else if !state.showsHearing && !state.typing && state.notice.isEmpty, let s = state.current?.seconds {
                    Text(String(format: "%.1fs", s))
                        .font(.system(size: 14, weight: .medium).monospacedDigit())
                        .foregroundColor(Look.text)
                }
            }
            if state.running || state.showsHearing {
                HotLine(working: state.running, listening: state.showsHearing)
            }
            if state.running && !state.typing && state.notice.isEmpty {
                RollingText(text: state.current?.now ?? "")
            } else if let detail = detail {
                Text(detail).font(.system(size: 12)).foregroundColor(Look.dim).lineLimit(2)
            }
            ConfirmBar(state: state)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .frame(width: 400, alignment: .leading)
        .background(Look.night)
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .overlay(RoundedRectangle(cornerRadius: 10).stroke(Look.edge, lineWidth: 1))
        .preferredColorScheme(.dark)
    }

    private var title: String {
        if state.showsHearing { return state.heard.isEmpty ? "Listening" : state.heard }
        if !state.notice.isEmpty { return state.notice }
        return state.current?.task ?? "Halo Jump"
    }

    private var detail: String? {
        if state.showsHearing || state.typing || !state.notice.isEmpty { return nil }
        guard let run = state.current else { return nil }
        return run.message.isEmpty ? nil : run.message
    }
}

final class HUD {
    static let shared = HUD()
    private var panel: HUDPanel?
    private var hideWork: DispatchWorkItem?

    func show() {
        hideWork?.cancel()
        if panel == nil {
            let p = HUDPanel(contentRect: NSRect(x: 0, y: 0, width: 420, height: 200),
                             styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
            p.isFloatingPanel = true
            p.level = .statusBar
            p.backgroundColor = .clear
            p.isOpaque = false
            p.hasShadow = true
            p.hidesOnDeactivate = false
            p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
            let host = NSHostingView(rootView: HUDView(state: AppState.shared))
            host.sizingOptions = [.intrinsicContentSize]
            p.contentView = host
            panel = p
        }
        guard let p = panel else { return }
        if let screen = NSScreen.main ?? NSScreen.screens.first {
            p.contentView?.layoutSubtreeIfNeeded()
            var size = p.contentView?.fittingSize ?? .zero
            if size.width < 200 { size.width = 420 }
            if size.height < 44 { size.height = 64 }
            let f = screen.visibleFrame
            p.setFrame(NSRect(x: f.midX - size.width / 2, y: f.maxY - size.height - 14,
                              width: size.width, height: size.height), display: true)
        }
        if !p.isVisible { say("card shown") }
        p.orderFrontRegardless()
    }

    func openTypeBox() {
        let s = AppState.shared
        guard !s.showsHearing else { return }
        s.notice = ""
        s.typing = true
        show()
        DispatchQueue.main.async {
            self.show()  // resize now that the box is in
            self.panel?.makeKey()  // takes typing without pulling your app out of the front
        }
    }

    func closeTypeBox() {
        AppState.shared.typing = false
        AppState.shared.input = ""
        panel?.resignKey()
        hide(after: 0)
    }

    func hide(after seconds: Double) {
        hideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            let s = AppState.shared
            if !s.running && !s.showsHearing && !s.typing && s.confirm == nil { self?.panel?.orderOut(nil) }
        }
        hideWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }
}
