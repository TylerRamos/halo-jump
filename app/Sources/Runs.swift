// One request on screen: its steps as they happen, its result, and the question it may ask.

import SwiftUI

/// Asked before anything risky. Deliberately has no Enter shortcut, so typing can't approve it by accident.
struct ConfirmBar: View {
    @ObservedObject var state: AppState
    var body: some View {
        if let c = state.confirm {
            VStack(alignment: .leading, spacing: 10) {
                Text(c.text)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundColor(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 8) {
                    Button("Allow") { state.answer(true) }.buttonStyle(FlatButton(strong: true))
                    Button("Don't") { state.answer(false) }.buttonStyle(FlatButton())
                }
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Look.flame, lineWidth: 1))
        }
    }
}

/// Turns an engine line like "✓ click Send  [planner 0.1ms · act 6ms]" into plain words.
func plainStep(_ line: String) -> String {
    var t = line.trimmingCharacters(in: .whitespaces)
    if let r = t.range(of: "  [") { t = String(t[..<r.lowerBound]) }
    for mark in ["✓", "✔", "✗", "📷", "⚡", "↺", "…", "⚠"] where t.hasPrefix(mark) {
        t = String(t.dropFirst(mark.count)).trimmingCharacters(in: .whitespaces)
    }
    return t.prefix(1).uppercased() + String(t.dropFirst())
}

/// One line of text that rolls to the next.
struct RollingText: View {
    let text: String
    var size: CGFloat = 13
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        ZStack(alignment: .leading) {
            Text(text)
                .font(.system(size: size))
                .foregroundColor(Look.text)
                .lineLimit(1)
                .id(text)
                .transition(still ? .opacity : .asymmetric(
                    insertion: .offset(y: 12).combined(with: .opacity),
                    removal: .offset(y: -12).combined(with: .opacity)))
        }
        .frame(maxWidth: .infinity, minHeight: size + 7, alignment: .leading)
        .clipped()
        .animation(.easeOut(duration: 0.2), value: text)
    }
}

/// What's happening now, with the last few finished steps settling above it.
struct LiveSteps: View {
    let run: Run
    @Environment(\.accessibilityReduceMotion) private var still

    private var finished: [(Int, String)] {
        let done = run.steps.enumerated().filter { $0.element.hasPrefix("✓") }
        return done.suffix(3).map { ($0.offset, plainStep($0.element)) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            ForEach(finished, id: \.0) { item in
                HStack(spacing: 8) {
                    Image(systemName: "checkmark").font(.system(size: 9, weight: .bold)).frame(width: 10)
                    Text(item.1).font(.system(size: 12)).lineLimit(1)
                }
                .foregroundColor(Look.dim)
                .transition(still ? .opacity : .offset(y: 8).combined(with: .opacity))
            }
            HStack(spacing: 8) {
                PulseDot().frame(width: 10)
                RollingText(text: run.now)
            }
        }
        .animation(.easeOut(duration: 0.22), value: finished.last?.0 ?? -1)
    }
}

struct PulseDot: View {
    @State private var dim = false
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        Circle().fill(Look.flame).frame(width: 6, height: 6)
            .opacity(dim ? 0.35 : 1)
            .onAppear {
                guard !still else { return }
                withAnimation(.easeInOut(duration: 0.6).repeatForever(autoreverses: true)) { dim = true }
            }
    }
}

struct RunRow: View {
    let run: Run
    let latest: Bool
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 16) {
                Text(run.task)
                    .font(.system(size: 15, weight: .medium))
                    .foregroundColor(latest ? Look.text : Look.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                Spacer(minLength: 0)
                time
            }
            if !run.message.isEmpty {
                Text(run.message)
                    .font(.system(size: 13))
                    .foregroundColor(run.status == .failed ? Look.bad : Look.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
            if run.status == .working {
                LiveSteps(run: run)
            } else if !run.steps.isEmpty {
                Button(open ? "Hide steps" : "Show steps") { open.toggle() }
                    .buttonStyle(.plain)
                    .font(.system(size: 12))
                    .foregroundColor(Look.dim)
                if open { steps(run.steps) }
            }
        }
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private var time: some View {
        if run.status == .working {
            TimelineView(.periodic(from: run.started, by: 0.1)) { context in
                clock(max(0, context.date.timeIntervalSince(run.started)), Look.flame)
            }
        } else if let s = run.seconds {
            clock(s, latest ? Look.text : Look.dim)
        } else if run.status == .waiting {
            HStack(spacing: 8) {
                Text("Up next").font(.system(size: 12)).foregroundColor(Look.dim)
                Button { AppState.shared.drop(run.id) } label: {
                    Image(systemName: "xmark").font(.system(size: 9, weight: .semibold)).foregroundColor(Look.dim)
                        .frame(width: 18, height: 18).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Remove from the queue")
            }
        }
    }

    private func clock(_ seconds: Double, _ color: Color) -> some View {
        Text(String(format: "%.1fs", seconds))
            .font(.system(size: 15, weight: .medium).monospacedDigit())
            .foregroundColor(color)
    }

    private func steps(_ all: [String]) -> some View {
        let lines = all.filter { !$0.hasPrefix("…") }
        return VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                Text(plainStep(line))
                    .font(.system(size: 12))
                    .foregroundColor(Look.dim)
                    .lineLimit(2)
            }
        }
    }
}
