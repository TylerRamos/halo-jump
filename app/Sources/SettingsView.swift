// The four settings pages.

import AppKit
import SwiftUI

struct PermissionRow: View {
    let name: String
    let why: String
    let on: Bool
    let allow: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 16) {
            VStack(alignment: .leading, spacing: 2) {
                Text(name).font(.system(size: 14, weight: .medium)).foregroundColor(Look.text)
                Text(why).font(.system(size: 12)).foregroundColor(Look.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            if on {
                Text("On").font(.system(size: 13)).foregroundColor(Look.dim)
            } else {
                Button("Allow", action: allow).buttonStyle(FlatButton(strong: true))
            }
        }
        .padding(.vertical, 8)
    }
}

/// The chosen row in a list: lit from the edge, like a coal.
struct PickedGlow: ViewModifier {
    let on: Bool
    var over = false

    func body(content: Content) -> some View {
        content
            .background(RoundedRectangle(cornerRadius: 7)
                .fill(on ? Look.glow.opacity(0.10) : over ? Color.white.opacity(0.05) : Color.clear))
            .overlay(RoundedRectangle(cornerRadius: 7).stroke(on ? Look.glow.opacity(0.75) : Color.clear, lineWidth: 1))
            .shadow(color: on ? Look.glow.opacity(0.45) : Color.clear, radius: 9)
            .animation(.easeOut(duration: 0.18), value: on)
    }
}

struct ModelRow: View {
    let model: ModelInfo
    let picked: Bool
    let pick: () -> Void
    @State private var over = false

    var body: some View {
        Button(action: pick) {
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.name).font(.system(size: 13, weight: .medium)).foregroundColor(Look.text).lineLimit(1)
                    Text(detail).font(.system(size: 11)).foregroundColor(Look.dim).lineLimit(1)
                }
                Spacer(minLength: 0)
                if picked {
                    Image(systemName: "checkmark")
                        .font(.system(size: 12, weight: .bold))
                        .foregroundColor(Look.glow)
                        .shadow(color: Look.glow.opacity(0.8), radius: 5)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .modifier(PickedGlow(on: picked, over: over))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { over = $0 }
        .accessibilityAddTraits(picked ? .isSelected : [])
        .help(model.id)
    }

    private var detail: String {
        var parts = [model.price]
        if model.sees { parts.append("reads images") }
        if model.good { parts.append("quick in our tests") }
        return parts.joined(separator: "  ")
    }
}

enum SettingsTab: String, CaseIterable, Identifiable {
    case model = "Model", microphone = "Microphone", permissions = "Permissions", key = "OpenRouter"
    var id: String { rawValue }
}

/// A dropdown in the app's own style. The open list is drawn by `DropdownList`, above everything else.
struct DropdownButton: View {
    let text: String
    @Binding var open: Bool

    var body: some View {
        Button { open.toggle() } label: {
            HStack(spacing: 6) {
                Text(text).font(.system(size: 13)).foregroundColor(Look.text)
                Spacer(minLength: 0)
                Image(systemName: "chevron.down")
                    .font(.system(size: 9, weight: .semibold))
                    .foregroundColor(Look.dim)
                    .rotationEffect(.degrees(open ? 180 : 0))
            }
            .padding(.horizontal, 10)
            .frame(width: 118, height: 32)
            .background(RoundedRectangle(cornerRadius: 6).fill(Look.raised))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(open ? Look.dim : Color.clear, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Sort by \(text)")
    }
}

struct DropdownRow: View {
    let text: String
    var detail: String? = nil
    let picked: Bool
    let pick: () -> Void
    @State private var over = false

    var body: some View {
        Button(action: pick) {
            HStack {
                VStack(alignment: .leading, spacing: 1) {
                    Text(text).font(.system(size: 13)).foregroundColor(Look.text)
                    if let detail = detail {
                        Text(detail).font(.system(size: 11)).foregroundColor(Look.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 0)
                if picked { Circle().fill(Look.flame).frame(width: 5, height: 5) }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, detail == nil ? 0 : 6)
            .frame(minHeight: 30)
            .background(RoundedRectangle(cornerRadius: 5).fill(over ? Color.white.opacity(0.08) : Color.clear))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { over = $0 }
        .accessibilityAddTraits(picked ? .isSelected : [])
    }
}

struct PageButton: View {
    let icon: String
    let label: String
    let enabled: Bool
    let go: () -> Void

    var body: some View {
        Button(action: go) {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .semibold))
                .foregroundColor(enabled ? Look.text : Look.edge)
                .frame(width: 30, height: 28)
                .background(RoundedRectangle(cornerRadius: 6).fill(enabled ? Look.raised : Color.clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .accessibilityLabel(label)
    }
}

/// Every model, a page at a time. A page holds as many rows as the window has room for.
struct ModelsPage: View {
    @ObservedObject var store: SettingsStore
    private let rowHeight: CGFloat = 50

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                TextField("Search models", text: $store.query)
                    .textFieldStyle(.plain)
                    .font(.system(size: 13))
                    .foregroundColor(Look.text)
                    .padding(.horizontal, 10)
                    .frame(height: 32)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Look.raised))
                DropdownButton(text: store.order.rawValue, open: $store.menuOpen)
            }
            GeometryReader { space in
                page(size: max(1, Int(space.size.height / rowHeight)))
            }
        }
        .overlay(alignment: .topTrailing) {
            if store.menuOpen {
                ZStack(alignment: .topTrailing) {
                    Color.black.opacity(0.001)  // a click anywhere else closes it
                        .contentShape(Rectangle())
                        .onTapGesture { store.menuOpen = false }
                    menu.padding(.top, 38)
                }
            }
        }
        .onChange(of: store.query) { _ in store.page = 0 }
        .onChange(of: store.order) { _ in store.page = 0 }
        .onChange(of: store.seesOnly) { _ in store.page = 0 }
    }

    private var menu: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(ModelOrder.allCases) { o in
                DropdownRow(text: o.rawValue, picked: store.order == o) {
                    store.order = o
                    store.menuOpen = false
                }
            }
            Rectangle().fill(Look.edge).frame(height: 1).padding(.vertical, 4)
            DropdownRow(text: "Reads images only", picked: store.seesOnly) {
                store.seesOnly.toggle()
                store.menuOpen = false
            }
        }
        .padding(5)
        .frame(width: 178)
        .background(RoundedRectangle(cornerRadius: 8).fill(Look.menu))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Look.edge, lineWidth: 1))
        .shadow(color: Color.black.opacity(0.5), radius: 14, x: 0, y: 6)
    }

    @ViewBuilder private func page(size: Int) -> some View {
        // One row's height is kept for the page controls.
        let rows = max(1, size - 1)
        let list = store.shown
        let pages = max(1, (list.count + rows - 1) / rows)
        let now = min(store.page, pages - 1)
        let first = now * rows
        let last = min(first + rows, list.count)
        VStack(alignment: .leading, spacing: 0) {
            if store.loading {
                Text("Loading models").font(.system(size: 13)).foregroundColor(Look.dim)
            } else if !store.problem.isEmpty {
                Text(store.problem).font(.system(size: 13)).foregroundColor(Look.bad)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Try again") { store.loadModels() }.buttonStyle(FlatButton()).padding(.top, 8)
            } else if list.isEmpty {
                Text("No model matches that.").font(.system(size: 13)).foregroundColor(Look.dim)
            } else {
                ForEach(Array(list[first..<last])) { m in
                    ModelRow(model: m, picked: m.id == store.current) { store.pick(m) }
                        .padding(.horizontal, 2)
                        .frame(height: rowHeight)
                        .zIndex(m.id == store.current ? 1 : 0)
                }
            }
            Spacer(minLength: 0)
            if !list.isEmpty {
                HStack(spacing: 6) {
                    Text("\(first + 1) to \(last) of \(list.count)")
                    Spacer()
                    Text("Price per million tokens")
                    PageButton(icon: "chevron.left", label: "Previous page", enabled: now > 0) { store.page = now - 1 }
                    PageButton(icon: "chevron.right", label: "Next page", enabled: now < pages - 1) { store.page = now + 1 }
                }
                .font(.system(size: 11).monospacedDigit())
                .foregroundColor(Look.dim)
                .frame(height: 34)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

struct MicrophonePage: View {
    @StateObject private var test = MicTest()
    @State private var mics: [Microphone] = []
    @State private var picked = Microphones.picked
    private let tick = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 8) {
                Text("Say something. The bar should move.").font(.system(size: 13)).foregroundColor(Look.dim)
                GeometryReader { space in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Look.raised)
                        Capsule().fill(Look.flame).frame(width: max(6, space.size.width * min(1, test.level * 1.6)))
                    }
                }
                .frame(height: 6)
                .accessibilityHidden(true)
                if !test.problem.isEmpty {
                    Text(test.problem).font(.system(size: 12)).foregroundColor(Look.bad)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    DropdownRow(text: "Same as the Mac", detail: "Follows System Settings", picked: picked.isEmpty) { pick("") }
                        .modifier(PickedGlow(on: picked.isEmpty))
                    ForEach(mics) { m in
                        DropdownRow(text: m.name, picked: picked == m.id) { pick(m.id) }
                            .modifier(PickedGlow(on: picked == m.id))
                    }
                    if !picked.isEmpty && !mics.contains(where: { $0.id == picked }) {
                        Text("Your microphone is unplugged, so the Mac's own is used for now.")
                            .font(.system(size: 12)).foregroundColor(Look.dim).padding(10)
                    }
                }
                .padding(10)  // room for the glow
            }
        }
        .onAppear {
            mics = Microphones.all()
            test.start()
        }
        .onDisappear { test.stop() }
        .onReceive(tick) { _ in
            let now = Microphones.all()
            if now != mics || test.outOfDate {
                mics = now
                test.start()
            }
        }
    }

    private func pick(_ id: String) {
        picked = id
        Microphones.picked = id
        Listener.shared.microphoneChanged()
        test.start()
    }
}

struct SettingsView: View {
    @ObservedObject var state: AppState
    @ObservedObject var store = SettingsStore.shared
    private let tick = Timer.publish(every: 2, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 16) {
                ForEach(SettingsTab.allCases) { t in tab(t) }
                Spacer(minLength: 0)
                Button("Done") {
                    if store.menuOpen { store.menuOpen = false } else { state.settings = false }
                }
                .buttonStyle(FlatButton())
                .keyboardShortcut(.cancelAction)
            }
            .padding(.top, 16)
            switch store.tab {
            case .model: ModelsPage(store: store)
            case .microphone: MicrophonePage()
            case .permissions: ScrollView { permissions }
            case .key: apiKey
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .onAppear {
            // Open on whatever still needs doing.
            if !store.accessibility { store.tab = .permissions } else if !state.hasKey { store.tab = .key }
            store.refreshPermissions()
            if store.models.isEmpty { store.loadModels() }
        }
        .onDisappear { store.menuOpen = false }
        .onReceive(tick) { _ in if store.tab == .permissions { store.refreshPermissions() } }
    }

    private func tab(_ t: SettingsTab) -> some View {
        let on = store.tab == t
        return Button {
            store.menuOpen = false
            store.tab = t
        } label: {
            Text(t.rawValue)
                .font(.system(size: 13, weight: on ? .semibold : .regular))
                .fixedSize()
                .foregroundColor(on ? Look.text : Look.dim)
                .padding(.vertical, 5)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(on ? Look.flame : Color.clear).frame(height: 1.5)
                }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private var permissions: some View {
        VStack(alignment: .leading, spacing: 4) {
            PermissionRow(name: "Accessibility", why: "Reads and clicks in your apps. Turn on \(store.engineApp), which runs the engine.",
                          on: store.accessibility) { store.allow("accessibility") }
            PermissionRow(name: "Screen Recording", why: "Optional. Lets it look at apps it can't read as text. Turn on \(store.engineApp), then reopen it.",
                          on: store.screen) { store.allow("screen") }
            PermissionRow(name: "Microphone", why: "Hears you while you talk to it.", on: store.microphone) { store.allow("microphone") }
            PermissionRow(name: "Speech Recognition", why: "Turns what you say into text, on this Mac when it can.",
                          on: store.speech) { store.allow("speech") }
        }
    }

    private var apiKey: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("OpenRouter API key").font(.system(size: 15, weight: .semibold)).foregroundColor(Look.text)
            if state.keyShown.isEmpty || store.replacingKey {
                Text(state.keyShown.isEmpty ? "One key runs every model in the list. Paste yours to start." : "The new key replaces the one you have now.")
                    .font(.system(size: 13)).foregroundColor(Look.dim)
                keyField
            } else {
                savedKey
            }
            Link("Get a key at openrouter.ai/keys", destination: URL(string: "https://openrouter.ai/keys")!)
                .font(.system(size: 12))
                .foregroundColor(Look.text)
            Text(store.keyNote.isEmpty ? "Stays on this Mac, readable only by you." : store.keyNote)
                .font(.system(size: 12)).foregroundColor(Look.dim)
        }
    }

    private var savedKey: some View {
        HStack(spacing: 10) {
            Image(systemName: "checkmark.circle.fill").font(.system(size: 14)).foregroundColor(Look.flame)
            Text(state.keyShown)
                .font(.system(size: 13, design: .monospaced))
                .foregroundColor(Look.text)
                .lineLimit(1)
                .accessibilityLabel("A key ending in \(String(state.keyShown.suffix(4))) is saved")
            Spacer(minLength: 0)
            Button("Replace") {
                store.keyNote = ""
                store.replacingKey = true
            }
            .buttonStyle(FlatButton())
        }
        .padding(.horizontal, 12)
        .frame(height: 44)
        .background(RoundedRectangle(cornerRadius: 8).fill(Look.raised))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Look.edge, lineWidth: 1))
    }

    private var keyField: some View {
        HStack(spacing: 8) {
            SecureField("sk-or-...", text: $store.key)
                .textFieldStyle(.plain)
                .font(.system(size: 13))
                .foregroundColor(Look.text)
                .padding(.horizontal, 10)
                .frame(height: 32)
                .background(RoundedRectangle(cornerRadius: 6).fill(Look.raised))
                .onSubmit { store.saveKey() }
            Button("Save") { store.saveKey() }.buttonStyle(FlatButton(strong: true)).disabled(store.key.isEmpty)
            if store.replacingKey {
                Button("Cancel") {
                    store.key = ""
                    store.replacingKey = false
                }
                .buttonStyle(FlatButton())
            }
        }
    }
}
