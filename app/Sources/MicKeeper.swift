// Keeps the microphone alive. Once you turn it on, only you turn it off: anything else that stops it
// (headphones connecting, sleep, macOS changing the sound setup, speech recognition giving up) is
// noticed here and put right. No Mac frameworks and no clock of its own, so scripts/test_app.sh can
// put it through failures that are hard to cause by hand.

struct MicKeeper {
    enum Fix: Equatable { case nothing, dropMic, openMic, startSpeech }

    private(set) var wanted = false
    private(set) var open = false
    private(set) var speech = false  // the recognizer is running
    private(set) var failures = 0  // times in a row the microphone was lost
    private(set) var speechFailures = 0  // times in a row the recognizer gave up at once

    private var openAt = 0.0  // when to try next
    private var speechAt = 0.0
    private var openedAt = 0.0
    private var lastBuffer = 0.0
    private var lastSignal = 0.0
    private var staleChecks = 0

    /// Worth telling the person about? One quick reconnect isn't.
    var trouble: String {
        if !wanted { return "" }
        if failures >= 2 { return "Lost the microphone. Reconnecting" }
        if speechFailures >= 3 { return "Speech recognition stopped. Restarting it" }
        return ""
    }

    /// Wait longer after each failure, up to 5 seconds.
    static func pause(_ failures: Int) -> Double {
        var wait = 0.3
        for _ in 0..<max(0, min(failures - 1, 5)) { wait *= 2 }
        return min(wait, 5)
    }

    mutating func turnOn(_ now: Double) {
        self = MicKeeper()
        wanted = true
        openAt = now
    }

    mutating func turnOff() { self = MicKeeper() }

    mutating func opened(_ now: Double) {
        open = true
        speech = false
        openedAt = now
        lastBuffer = now
        lastSignal = now
        speechAt = now
        staleChecks = 0
    }

    /// The microphone stopped, or wouldn't start.
    mutating func lost(_ now: Double) {
        open = false
        speech = false
        failures += 1
        openAt = now + Self.pause(failures)
    }

    /// Another microphone was picked: not a failure, just open it again.
    mutating func reopen(_ now: Double) {
        open = false
        speech = false
        openAt = now + 0.3
    }

    /// Sound came in. A working microphone is never perfectly silent, so all zeros means it's dead.
    mutating func buffer(_ now: Double, allZero: Bool) {
        lastBuffer = now
        staleChecks = 0
        guard !allZero else { return }
        lastSignal = now
        if now - openedAt > 10 { failures = 0 }
    }

    mutating func speechBegan() { speech = true }

    /// It worked for a while: whatever was wrong is over.
    mutating func speechWorked() { speechFailures = 0 }

    mutating func speechEnded(_ now: Double, after seconds: Double) {
        speech = false
        speechFailures = seconds < 1 ? speechFailures + 1 : 0
        speechAt = now + (speechFailures == 0 ? 0.05 : Self.pause(speechFailures))
    }

    /// Called twice a second: what needs doing?
    mutating func check(_ now: Double) -> Fix {
        guard wanted else { return .nothing }
        if !open { return now >= openAt ? .openMic : .nothing }
        // Twice in a row, so a busy moment in the app isn't mistaken for a dead microphone.
        staleChecks = now - lastBuffer > 1.5 ? staleChecks + 1 : 0
        if staleChecks >= 2 { return .dropMic }
        // A muted microphone looks the same as a dead one, so try that less and less often.
        if now - lastSignal > 10 * Double(1 << min(failures, 3)) { return .dropMic }
        if !speech && now >= speechAt { return .startSpeech }
        return .nothing
    }
}
