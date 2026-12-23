// Every request, and what is being heard, waited for or asked right now.

import AppKit
import SwiftUI

struct Confirm: Equatable {
    let id: Int
    let text: String
}

/// How much Halo Jump does without asking.
enum ControlMode: String, CaseIterable, Identifiable {
    case manual, ask, auto
    var id: String { rawValue }

    var title: String {
        switch self {
        case .manual: return "Manual"
        case .ask: return "Ask first"
        case .auto: return "Full auto"
        }
    }

    var detail: String {
        switch self {
        case .manual: return "You approve every step"
        case .ask: return "Asks before sending, buying or deleting"
        case .auto: return "Sends without asking. Still asks about money and deleting"
        }
    }
}

enum RunStatus { case waiting, working, done, failed, replaced }

/// One request and what came of it.
struct Run: Identifiable {
    let id: Int
    var task: String
    var attempt = 0  // goes up each time a spoken request grows
    var started = Date()
    var steps: [String] = []
    var now = "Starting"  // what it's doing this moment
    var status: RunStatus = .working
    var sure = true  // clearly meant for Halo Jump
    var message = ""
    var seconds: Double? = nil
}

final class AppState: ObservableObject {
    static let shared = AppState()

    @Published var input = ""
    @Published var runs: [Run] = []
    @Published var listening = false
    @Published var heard = ""
    @Published var passedOver = ""  // heard, but taken for a video or a side conversation
    @Published var staysOn = false  // the microphone stays on between requests
    @Published var micTrouble = ""  // it's on, but being reconnected
    @Published var confirm: Confirm? = nil
    @Published var notice = ""  // a problem or greeting that isn't about a request
    @Published var connected = true
    @Published var model = ""
    @Published var hasKey = true
    @Published var keyShown = ""  // the saved key as dots and its last four characters
    @Published var mode: ControlMode = .ask
    @Published var settings = false  // the settings page is open
    @Published var typing = false  // the type box in the floating card (⌃⌥K)
    private var nextID = 1
    private var liveID: Int? = nil  // the request being spoken right now

    /// Something is being heard now. An open microphone in a quiet room shows nothing.
    var showsHearing: Bool { listening && (!staysOn || !heard.isEmpty) }

    /// The one being worked on, or the last one that was.
    var current: Run? { runs.first { $0.status == .working } ?? runs.last { $0.status != .waiting } }
    var running: Bool { runs.contains { $0.status == .working } }
    var waiting: [Run] { runs.filter { $0.status == .waiting } }
    /// Working on something other than the request being spoken right now?
    var busyWithAnother: Bool { runs.contains { $0.status == .working && $0.id != liveID } }

    /// A finished request, typed or spoken. If something is running, work out what it means for that.
    /// `sure`: it was clearly meant for Halo Jump (typed, said with its name, or said with the key held).
    func submit(_ raw: String, sure: Bool = true) {
        let task = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !task.isEmpty else { return }
        input = ""
        typing = false
        guard running, let now = current else { return start(task, sure: sure) }
        if sure, confirm != nil, let yes = Self.reply(task) { return answer(yes) }
        Engine.call("route", body: ["text": task, "running": now.task, "queued": waiting.map(\.task), "sure": sure]) { d in
            switch d?["do"] as? String {
            case "ignore": break
            case "stop": self.stop()
            case "replace" where self.running: self.start(task, sure: sure)
            default:
                guard self.running else { return self.start(task, sure: sure) }
                self.runs.append(Run(id: self.newID(), task: task, status: .waiting, sure: sure))
                HUD.shared.show()
            }
        }
    }

    /// "Send it" or "don't", said to a question on screen. Only the clearest words count.
    private static func reply(_ text: String) -> Bool? {
        let t = text.lowercased().trimmingCharacters(in: .punctuationCharacters)
        if ["allow", "allow it", "send it", "yes send it", "yes", "go ahead"].contains(t) { return true }
        if ["don't", "don't send it", "no", "no don't"].contains(t) { return false }
        return nil
    }

    private func start(_ task: String, sure: Bool) {
        liveID = nil
        launch(add(task), ["task": task, "unsure": !sure])
    }

    /// A spoken request, sent again each time it grows. The engine starts on what's safe and holds the
    /// rest until `phase` says the sentence is far enough along.
    func hear(_ words: String, seq: Int, phase: Int, sure: Bool) {
        let task = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !task.isEmpty else { return }
        let id: Int
        if let live = liveID, let i = index(live) {
            runs[i].task = task
            runs[i].steps = []
            runs[i].attempt += 1
            confirm = nil
            id = live
        } else {
            id = add(task)
            liveID = id
        }
        launch(id, ["task": task, "unsure": !sure, "live": ["seq": seq, "phase": phase]])
    }

    /// The sentence is complete: what's said next is another request.
    func sealLive() { liveID = nil }

    /// The microphone went away halfway through a sentence. Never act on half a message.
    func dropLive(quietly: Bool = false) {
        guard let id = liveID else { return }
        liveID = nil
        guard index(id) != nil else { return }
        Engine.post("stop", [:])
        if !quietly { tell("The microphone went off before you finished, so I stopped there.") }
    }

    private func newID() -> Int {
        nextID += 1
        return nextID
    }

    private func add(_ task: String) -> Int {
        if let i = runs.firstIndex(where: { $0.status == .working }) {
            runs[i].status = .replaced
            runs[i].message = "Changed to your next request"
        }
        let id = newID()
        // Ahead of anything still waiting its turn.
        runs.insert(Run(id: id, task: task), at: runs.firstIndex { $0.status == .waiting } ?? runs.count)
        if runs.count > 50 { runs.removeFirst(runs.count - 50) }
        notice = ""
        confirm = nil
        stepAside()
        return id
    }

    /// Let the app you were using come to the front again before the engine starts.
    private func stepAside() {
        if NSApp.isActive { NSApp.deactivate() }
    }

    /// Start whatever has waited longest.
    private func startNext() {
        guard !running, let i = runs.firstIndex(where: { $0.status == .waiting }) else { return }
        runs[i].status = .working
        runs[i].started = Date()
        stepAside()
        launch(runs[i].id, ["task": runs[i].task, "unsure": !runs[i].sure])
    }

    func drop(_ id: Int) {
        runs.removeAll { $0.id == id && $0.status == .waiting }
    }

    private func launch(_ id: Int, _ body: [String: Any]) {
        guard let start = index(id) else { return }
        let attempt = runs[start].attempt
        say("run requested (attempt \(attempt))")
        HUD.shared.show()
        Task { @MainActor in
            do {
                let (bytes, resp) = try await URLSession.shared.bytes(for: Engine.request("run", body: body))
                let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
                if code == 409 { self.fail(id, attempt, "Still stopping the last request. Try again."); return }
                if code == 403 { self.fail(id, attempt, "The engine didn't accept this app. Restart scripts/start.sh."); return }
                if code != 200 { self.fail(id, attempt, "The engine answered with an error (\(code))."); return }
                for try await line in bytes.lines {
                    guard let data = line.data(using: .utf8),
                          let event = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { continue }
                    if event["type"] as? String == "replaced" { return }
                    if self.isNewest(id, attempt) { self.handle(id, event) }
                }
                self.fail(id, attempt, "The engine stopped before the task finished.")
            } catch {
                say("engine request failed: \(error)")
                self.fail(id, attempt, "Can't reach the engine. Start it with scripts/start.sh.")
            }
        }
    }

    /// Only the newest version of a request may change what's on screen.
    private func isNewest(_ id: Int, _ attempt: Int) -> Bool {
        guard let i = index(id) else { return false }
        return runs[i].attempt == attempt
    }

    private func fail(_ id: Int, _ attempt: Int, _ text: String) {
        if isNewest(id, attempt) { finish(id, false, text) }
    }

    /// Events from a request that was replaced are ignored.
    private func index(_ id: Int) -> Int? {
        guard let i = runs.firstIndex(where: { $0.id == id }), runs[i].status == .working else { return nil }
        return i
    }

    private func handle(_ id: Int, _ event: [String: Any]) {
        guard let i = index(id) else { return }
        switch event["type"] as? String {
        case "log":
            if let text = event["text"] as? String, !text.isEmpty { runs[i].steps.append(text) }
        case "sent":
            if id == liveID {  // it's out: nothing said now can change it
                liveID = nil
                Listener.shared.handled()
            }
        case "ignored":  // overheard, not a request
            runs.remove(at: i)
            confirm = nil
            if id == liveID {
                liveID = nil
                Listener.shared.handled()
            }
            HUD.shared.hide(after: 0.3)
            startNext()
        case "doing":
            if let text = event["text"] as? String, runs[i].now != text { runs[i].now = text }
        case "point":
            if let x = event["x"] as? Double, let y = event["y"] as? Double {
                Pointer.shared.go(x: x, y: y, press: event["press"] as? Bool ?? false)
            }
        case "confirm":
            say("asks to confirm")
            confirm = Confirm(id: event["id"] as? Int ?? 0, text: event["text"] as? String ?? "Allow this step?")
            HUD.shared.show()
        case "done":
            finish(id, event["ok"] as? Bool ?? false, event["message"] as? String ?? "", seconds: event["seconds"] as? Double)
        case "error":
            finish(id, false, event["text"] as? String ?? "Something went wrong.")
        default:
            break
        }
    }

    private func finish(_ id: Int, _ ok: Bool, _ message: String, seconds: Double? = nil) {
        guard let i = index(id) else { return }
        say("finished: \(ok ? "ok" : "not ok") · \(message)")
        var text = message
        if let r = text.range(of: "  (proof:") { text = String(text[..<r.lowerBound]) }
        runs[i].status = ok ? .done : .failed
        runs[i].message = text
        runs[i].seconds = seconds ?? Date().timeIntervalSince(runs[i].started)
        confirm = nil
        if id == liveID {
            liveID = nil
            if ok { Listener.shared.handled() } else { Listener.shared.failed() }
        }
        Pointer.shared.hide()
        HUD.shared.show()
        HUD.shared.hide(after: ok ? 2.5 : 6)
        startNext()
    }

    /// Say what was heard and left alone, so a wrong guess is one click to put right.
    func passOver(_ text: String) {
        passedOver = text
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { if self.passedOver == text { self.passedOver = "" } }
    }

    func tell(_ text: String, for seconds: Double = 6) {
        notice = text
        HUD.shared.show()
        HUD.shared.hide(after: seconds)
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { if self.notice == text { self.notice = "" } }
    }

    func answer(_ allow: Bool) {
        guard let c = confirm else { return }
        Engine.post("confirm", ["id": c.id, "allow": allow])
        confirm = nil
    }

    /// Stop everything, including what was lined up.
    func stop() {
        runs.removeAll { $0.status == .waiting }
        Engine.post("stop", [:])
    }

    func setMode(_ m: ControlMode) {
        let before = mode
        mode = m
        Engine.call("mode", body: ["mode": m.rawValue]) { d in
            if d?["ok"] as? Bool != true { self.mode = before }
        }
    }

    func refreshHealth() {
        Engine.health { info in
            let up = info != nil
            let name = (info?["model"] as? String) ?? ""
            if self.connected != up { self.connected = up }
            if self.model != name { self.model = name }
            let key = info?["has_key"] as? Bool ?? true
            if self.hasKey != key { self.hasKey = key }
            let shown = info?["key"] as? String ?? ""
            if up && self.keyShown != shown { self.keyShown = shown }
            if let m = (info?["mode"] as? String).flatMap(ControlMode.init), self.mode != m { self.mode = m }
        }
    }
}
