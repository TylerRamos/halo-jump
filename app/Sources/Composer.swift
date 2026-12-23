// The box at the bottom: type, talk or stop.

import SwiftUI

/// The input. Always open: sending while a request is running replaces it.
struct Composer: View {
    @ObservedObject var state: AppState
    @FocusState private var focused: Bool
    @State private var playing = false
    private let tick = Timer.publish(every: 1.5, on: .main, in: .common).autoconnect()

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HotLine(working: state.running, listening: state.showsHearing)
            HStack(spacing: 10) {
                if state.showsHearing {
                    Text(state.heard.isEmpty ? "Listening" : state.heard)
                        .font(.system(size: 15))
                        .foregroundColor(Look.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                } else {
                    TextField(placeholder,
                              text: $state.input)
                        .textFieldStyle(.plain)
                        .font(.system(size: 15))
                        .foregroundColor(Look.text)
                        .focused($focused)
                        .onSubmit { state.submit(state.input) }
                }
                if state.running {
                    Button("Stop") { state.stop() }.buttonStyle(FlatButton())
                }
                Button {
                    Listener.shared.toggle()
                } label: {
                    Image(systemName: state.listening ? "mic.fill" : "mic")
                        .font(.system(size: 14, weight: .medium))
                        .foregroundColor(state.listening ? Look.night : Look.text)
                        .frame(width: 34, height: 34)
                        .background(Circle().fill(state.listening ? Look.flame : Look.raised))
                        .overlay(Circle().stroke(state.listening ? Color.clear : Look.edge, lineWidth: 1))
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(state.listening ? "Turn the microphone off" : "Turn the microphone on")
                .help(state.listening ? "Turn the microphone off" : "Keep listening (or hold \(TalkKey.label) to say one thing)")
            }
            .frame(minHeight: 32)
        }
        .onAppear { focused = true }
        .onReceive(tick) { _ in
            guard state.staysOn else { return }
            let now = soundIsPlaying()
            if playing != now { playing = now }
        }
    }

    private var placeholder: String {
        if state.staysOn && !state.micTrouble.isEmpty { return state.micTrouble }
        if state.staysOn { return playing ? "Listening. Over music, start with \u{201C}Hey Halo\u{201D}" : "Listening. Try \u{201C}Can you\u{2026}\u{201D}" }
        return state.running ? "Add something, or change it" : "Ask for something"
    }
}
