// Colors and the small pieces every screen shares.

import SwiftUI

enum Look {
    static let night = Color(red: 0.067, green: 0.062, blue: 0.086)
    static let raised = Color(red: 0.122, green: 0.112, blue: 0.155)
    static let menu = Color(red: 0.153, green: 0.141, blue: 0.196)
    static let edge = Color.white.opacity(0.09)
    static let text = Color(red: 0.933, green: 0.922, blue: 0.965)
    static let dim = text.opacity(0.60)
    static let flame = Color(red: 0.682, green: 0.478, blue: 1.0)  // anything alive: listening, working, picked
    static let glow = Color(red: 0.545, green: 0.302, blue: 0.965)
    static let bad = Color(red: 1.0, green: 0.443, blue: 0.482)  // only for things that went wrong
}

/// How loud you are, 0...1. Separate from AppState so it can update fast without redrawing everything.
final class MicLevel: ObservableObject {
    static let shared = MicLevel()
    @Published var value: CGFloat = 0
}

/// The one moving thing: still when idle, a spark runs along it while working, and it moves with your voice.
struct HotLine: View {
    let working: Bool
    let listening: Bool
    @ObservedObject private var mic = MicLevel.shared
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 30.0, paused: still || !(working || listening))) { context in
            Canvas { g, size in
                let t = context.date.timeIntervalSinceReferenceDate
                let mid = size.height / 2
                var path = Path()
                path.move(to: CGPoint(x: 0, y: mid))
                if listening {
                    let reach = 1.0 + mic.value * (mid - 2.0)
                    for x in stride(from: CGFloat(0), through: size.width, by: 3) {
                        let u = Double(x / max(size.width, 1))
                        let envelope = sin(u * Double.pi)
                        let wave = sin(u * 34.0 + t * 9.0) * envelope
                        path.addLine(to: CGPoint(x: x, y: mid + CGFloat(wave) * reach))
                    }
                    g.stroke(path, with: .color(Look.flame), lineWidth: 1.5)
                } else {
                    path.addLine(to: CGPoint(x: size.width, y: mid))
                    g.stroke(path, with: .color(working && still ? Look.flame : Look.edge), lineWidth: 1)
                    if working && !still {
                        let length = size.width * 0.28
                        let phase = CGFloat((t / 1.1).truncatingRemainder(dividingBy: 1.0))
                        let x = phase * (size.width + length) - length
                        var spark = Path()
                        spark.move(to: CGPoint(x: x, y: mid))
                        spark.addLine(to: CGPoint(x: x + length, y: mid))
                        let fade = GraphicsContext.Shading.linearGradient(
                            Gradient(colors: [Look.flame.opacity(0), Look.flame]),
                            startPoint: CGPoint(x: x, y: mid), endPoint: CGPoint(x: x + length, y: mid))
                        g.stroke(spark, with: fade, lineWidth: 2)
                    }
                }
            }
        }
        .frame(height: 22)
        .accessibilityHidden(true)
    }
}

struct FlatButton: ButtonStyle {
    var strong = false
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .semibold))
            .foregroundColor(strong ? Look.night : Look.text)
            .padding(.horizontal, 12)
            .frame(height: 28)
            .background(RoundedRectangle(cornerRadius: 6).fill(strong ? Look.text : Look.raised))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(strong ? Color.clear : Look.edge, lineWidth: 1))
            .opacity(configuration.isPressed ? 0.7 : 1)
    }
}
