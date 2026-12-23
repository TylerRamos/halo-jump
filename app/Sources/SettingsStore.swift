// Models, the OpenRouter key and permissions, as the engine reports them.

import AppKit
import AVFoundation
import Speech
import SwiftUI

struct ModelInfo: Identifiable {
    let id: String
    let name: String
    let input: Double?
    let output: Double?
    let sees: Bool
    let good: Bool

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String else { return nil }
        self.id = id
        name = d["name"] as? String ?? id
        input = d["input"] as? Double
        output = d["output"] as? Double
        sees = d["vision"] as? Bool ?? false
        good = d["good"] as? Bool ?? false
    }

    var price: String {
        guard let i = input, let o = output else { return "Price varies" }
        if i == 0 && o == 0 { return "Free" }
        return "$\(Self.money(i)) in, $\(Self.money(o)) out"
    }

    private static func money(_ v: Double) -> String {
        v < 0.1 ? String(format: "%.3f", v) : String(format: "%.2f", v)
    }
}

enum ModelOrder: String, CaseIterable, Identifiable {
    case fastest = "Fastest", cheapest = "Cheapest", name = "Name"
    var id: String { rawValue }
}

final class SettingsStore: ObservableObject {
    static let shared = SettingsStore()

    @Published var models: [ModelInfo] = []
    @Published var loading = false
    @Published var problem = ""
    @Published var query = ""
    @Published var order: ModelOrder = .fastest
    @Published var seesOnly = false
    @Published var page = 0
    @Published var tab: SettingsTab = .model
    @Published var menuOpen = false
    @Published var current = ""
    @Published var key = ""
    @Published var keyNote = ""
    @Published var replacingKey = false
    // Permissions. The first two belong to the app that runs the engine, the others to Halo Jump itself.
    @Published var accessibility = true
    @Published var screen = true
    @Published var microphone = true
    @Published var speech = true
    @Published var engineApp = "your terminal app"

    var shown: [ModelInfo] {
        let words = query.lowercased().split(separator: " ").map(String.init)
        var list = models.filter { m in
            let text = (m.name + " " + m.id).lowercased()
            return words.allSatisfy { text.contains($0) } && (!seesOnly || m.sees)
        }
        switch order {
        case .fastest: break  // the provider's own order, by recent speed
        case .cheapest: list.sort { ($0.input ?? 1e9) + ($0.output ?? 1e9) < ($1.input ?? 1e9) + ($1.output ?? 1e9) }
        case .name: list.sort { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
        }
        return list
    }

    func loadModels() {
        guard !loading else { return }
        loading = true
        problem = ""
        Engine.call("models", timeout: 20) { d in
            self.loading = false
            if let list = d?["models"] as? [[String: Any]] {
                self.models = list.compactMap { ModelInfo($0) }
                self.current = d?["current"] as? String ?? self.current
            } else {
                self.problem = d?["error"] as? String ?? "Couldn't reach the engine."
            }
        }
    }

    func pick(_ m: ModelInfo) {
        let before = current
        current = m.id
        Engine.call("model", body: ["model": m.id]) { d in
            if d?["ok"] as? Bool == true {
                AppState.shared.refreshHealth()
            } else {
                self.current = before
                self.problem = d?["error"] as? String ?? "Couldn't switch models."
            }
        }
    }

    func saveKey() {
        let value = key.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty else { return }
        key = ""
        Engine.call("key", body: ["key": value]) { d in
            let ok = d?["ok"] as? Bool == true
            self.keyNote = ok ? "Saved." : (d?["error"] as? String ?? "Couldn't save the key.")
            if ok {
                self.replacingKey = false
                AppState.shared.refreshHealth()
                self.loadModels()
            }
        }
    }

    func refreshPermissions() {
        let mic = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
        let words = SFSpeechRecognizer.authorizationStatus() == .authorized
        if microphone != mic { microphone = mic }
        if speech != words { speech = words }
        Engine.call("permissions") { d in
            guard let d = d, d["error"] == nil else { return }
            let a = d["accessibility"] as? Bool ?? false
            let s = d["screen"] as? Bool ?? false
            if self.accessibility != a { self.accessibility = a }
            if self.screen != s { self.screen = s }
            if let app = d["app"] as? String, !app.isEmpty, app != self.engineApp { self.engineApp = app }
        }
    }

    /// Ask with macOS's own prompt, and open the right page in System Settings if it was already answered.
    func allow(_ which: String) {
        switch which {
        case "microphone":
            if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
                AVCaptureDevice.requestAccess(for: .audio) { _ in DispatchQueue.main.async { self.refreshPermissions() } }
            } else {
                open("Privacy_Microphone")
            }
        case "speech":
            if SFSpeechRecognizer.authorizationStatus() == .notDetermined {
                SFSpeechRecognizer.requestAuthorization { _ in DispatchQueue.main.async { self.refreshPermissions() } }
            } else {
                open("Privacy_SpeechRecognition")
            }
        default:
            Engine.call("permissions", body: ["ask": which]) { _ in
                self.open(which == "screen" ? "Privacy_ScreenCapture" : "Privacy_Accessibility")
            }
        }
    }

    private func open(_ pane: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)") {
            NSWorkspace.shared.open(url)
        }
    }
}
