// The main window.

import AppKit
import SwiftUI

struct MainView: View {
    @ObservedObject var state: AppState
    @ObservedObject private var setup = SettingsStore.shared
    @State private var modeOpen = false

    var body: some View {
        Group {
            if state.settings { SettingsView(state: state) } else { home }
        }
        .padding(.horizontal, 24)
        .padding(.top, 12)
        .padding(.bottom, 16)
        .frame(minWidth: 440, idealWidth: 500, maxWidth: .infinity, minHeight: 360, idealHeight: 540, maxHeight: .infinity)
        .background(Look.night.ignoresSafeArea())
        .preferredColorScheme(.dark)
        .onAppear {
            state.refreshHealth()
            setup.refreshPermissions()
        }
    }

    private var home: some View {
        VStack(alignment: .leading, spacing: 0) {
            if state.runs.isEmpty { welcome } else { log }
            VStack(alignment: .leading, spacing: 10) {
                if !state.connected {
                    Text("The engine isn't running. Start it with scripts/start.sh.")
                        .font(.system(size: 12)).foregroundColor(Look.flame)
                }
                if !state.notice.isEmpty {
                    Text(state.notice).font(.system(size: 13)).foregroundColor(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !state.passedOver.isEmpty {
                    HStack(spacing: 10) {
                        Text("Heard \u{201C}\(state.passedOver)\u{201D}. Not for me?")
                            .font(.system(size: 12)).foregroundColor(Look.dim).lineLimit(1)
                        Spacer(minLength: 0)
                        Button("Do it") {
                            let words = state.passedOver
                            state.passedOver = ""
                            state.submit(words)
                        }
                        .buttonStyle(FlatButton())
                    }
                }
                ConfirmBar(state: state)
                Composer(state: state)
                HStack {
                    Button { modeOpen.toggle() } label: {
                        HStack(spacing: 5) {
                            Text(state.mode.title)
                            Image(systemName: "chevron.up").font(.system(size: 8, weight: .semibold))
                                .rotationEffect(.degrees(modeOpen ? 180 : 0))
                        }
                        .foregroundColor(state.mode == .auto ? Look.flame : Look.dim)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(state.mode.detail)
                    .accessibilityLabel("Control: \(state.mode.title)")
                    Spacer()
                    Button { state.settings = true } label: {
                        HStack(spacing: 5) {
                            Text(state.model.split(separator: "/").last.map(String.init) ?? "Settings")
                            Image(systemName: "gearshape")
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Model, API key and permissions")
                }
                .font(.system(size: 12))
                .foregroundColor(Look.dim)
                .lineLimit(1)
            }
            .padding(.top, 8)
        }
        .overlay(alignment: .bottomLeading) {
            if modeOpen {
                ZStack(alignment: .bottomLeading) {
                    Color.black.opacity(0.001)
                        .contentShape(Rectangle())
                        .onTapGesture { modeOpen = false }
                    modeMenu.padding(.bottom, 24)
                }
            }
        }
    }

    private var modeMenu: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(ControlMode.allCases) { m in
                DropdownRow(text: m.title, detail: m.detail, picked: state.mode == m) {
                    state.setMode(m)
                    modeOpen = false
                }
            }
        }
        .padding(5)
        .frame(width: 270)
        .background(RoundedRectangle(cornerRadius: 8).fill(Look.menu))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Look.edge, lineWidth: 1))
        .shadow(color: Color.black.opacity(0.5), radius: 14, x: 0, y: 6)
    }

    /// What a new user still has to do, in order.
    private var missing: String? {
        if !state.connected { return nil }
        if !setup.accessibility { return "Allow Accessibility so it can use your apps." }
        if !state.hasKey { return "Add your OpenRouter API key." }
        if state.model.isEmpty { return "Pick a model." }
        return nil
    }

    private var welcome: some View {
        VStack(alignment: .leading, spacing: 8) {
            Spacer()
            Text("Say it. It's done.")
                .font(.system(size: 28, weight: .semibold))
                .foregroundColor(Look.text)
            if let todo = missing {
                Text(todo).font(.system(size: 14)).foregroundColor(Look.dim)
                Button("Finish setup") { state.settings = true }.buttonStyle(FlatButton(strong: true)).padding(.top, 6)
            } else {
                Text("Works in the apps you already have. Try one:")
                    .font(.system(size: 14))
                    .foregroundColor(Look.dim)
                ForEach(["Play lofi on YouTube", "New note: call the dentist", "What's on my calendar today?"], id: \.self) { idea in
                    Button(idea) { state.input = idea }
                        .buttonStyle(.plain)
                        .font(.system(size: 14))
                        .foregroundColor(Look.text)
                        .padding(.top, 4)
                }
            }
            Spacer()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var log: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(state.runs) { run in
                        RunRow(run: run, latest: run.id == state.current?.id)
                        Rectangle().fill(run.id == state.current?.id ? Color.clear : Look.edge).frame(height: 1)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
            }
            .onChange(of: state.runs.count) { _ in proxy.scrollTo("end", anchor: .bottom) }
            .onChange(of: state.current?.steps.count ?? 0) { _ in proxy.scrollTo("end", anchor: .bottom) }
            .onChange(of: state.running) { _ in proxy.scrollTo("end", anchor: .bottom) }
        }
    }
}
