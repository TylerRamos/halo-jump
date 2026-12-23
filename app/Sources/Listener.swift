// Turns what the microphone hears into requests.

import AppKit
import AVFoundation
import Speech

/// Hears requests, one after another. Click the mic and it stays on; hold the key for a single request.
final class Listener {
    static let shared = Listener()

    private var audio: AVAudioEngine? = nil
    private let feed = SpeechFeed()
    private var recognizer = SFSpeechRecognizer()
    private var task: SFSpeechRecognitionTask?
    private var watcher: NSObjectProtocol? = nil
    private var keeper = MicKeeper()  // notices when the microphone or the recognizer stops
    private var heartbeat: Timer? = nil
    private var beats = 0
    private var usingPicked = true  // false while the picked microphone is unplugged
    private var awake: NSObjectProtocol? = nil  // stops macOS from slowing the app down while it listens
    var onLevel: ((Float) -> Void)? = nil  // the Microphone settings page, when it's open
    var isOn: Bool { on }
    private var now: Double { Date().timeIntervalSince1970 }
    private var openings = 0  // how many times the microphone was turned on
    private var justOpened = false  // you just clicked the mic, so the first thing said is for us
    private var talking = 0.0  // seconds of sound that produced no words
    private var on = false  // the microphone is open
    private var keyHeld = false
    private var stays = false  // keep listening after each request
    private var session = 0  // goes up with each request heard

    private var text = ""  // this request, without the name
    private var sure = false  // they said "Halo Jump" or held the key: it's meant for us
    private var latest = ""
    private var earlier = ""  // what was said before a pause: the recognizer can start over after one
    private var skip = 0  // words at the start that belong to a request already handled
    private var rawCount = 0  // words heard for this request, its name included
    private var sentRaw = 0
    private var calledOverSound = false
    private var lettingGo = false  // this sentence already failed
    private var maybeSound = false  // the speakers are in use, so this could be a song or a video
    private var logged = false
    private var changed = Date()
    private var peak: Float = 0
    private var useVocabulary = true
    private var lastError = 0

    private var seq = Int(Date().timeIntervalSince1970)  // numbers each version of what was said
    private var phase = 0  // 0 talking, 1 pausing, 2 finished
    private var sentWords = ""
    private var sentAt = Date.distantPast
    private var timers: [DispatchWorkItem] = []

    // MARK: turning it on and off

    /// The mic button.
    func toggle() {
        if stays {  // on, or still starting up
            close("clicked")
        } else {
            stays = true
            AppState.shared.staysOn = true
            if !on { open() }
        }
    }

    func keyDown() {
        keyHeld = true
        if on { sure = true } else { open() }
    }

    func keyUp() {
        guard keyHeld else { return }
        keyHeld = false
        guard on else { return }
        if !text.isEmpty && Date().timeIntervalSince(changed) > 0.3 { return endRequest() }
        // Still speaking a moment ago: wait briefly for the last word.
        let mine = session
        DispatchQueue.main.asyncAfter(deadline: .now() + (text.isEmpty ? 1.0 : 0.45)) {
            if mine == self.session { self.endRequest() }
        }
    }

    private func open() {
        // Already allowed: start this instant, so your first words aren't lost.
        if AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
           SFSpeechRecognizer.authorizationStatus() == .authorized {
            return startAudio()
        }
        AVCaptureDevice.requestAccess(for: .audio) { allowed in
            DispatchQueue.main.async {
                guard allowed else {
                    self.close("not allowed to use the microphone")
                    AppState.shared.tell("Allow the Microphone for Halo Jump in System Settings › Privacy & Security.")
                    return
                }
                SFSpeechRecognizer.requestAuthorization { status in
                    DispatchQueue.main.async {
                        guard status == .authorized else {
                            self.close("not allowed to use speech recognition")
                            AppState.shared.tell("Allow Speech Recognition for Halo Jump in System Settings › Privacy & Security.")
                            return
                        }
                        self.startAudio()
                    }
                }
            }
        }
    }

    private func startAudio() {
        guard !on, stays || keyHeld else { return }
        if !keeper.wanted {
            keeper.turnOn(now)
            startHeartbeat()
        }
        let engine = AVAudioEngine()  // a new one each time, so a changed or replugged microphone is picked up
        let feed = self.feed
        feed.clear()
        do {
            try Microphones.start(engine) { [weak engine] buffer, loud in
                feed.add(buffer)
                let seconds = Double(buffer.frameLength) / max(buffer.format.sampleRate, 1)
                DispatchQueue.main.async {
                    guard let engine = engine, engine === self.audio else { return }  // from before a reconnect
                    self.keeper.buffer(self.now, allZero: loud == 0)
                    self.peak = max(self.peak, loud)
                    self.checkRecognizer(loud, seconds: seconds)
                    self.onLevel?(loud)
                    guard AppState.shared.showsHearing else { return }
                    MicLevel.shared.value = MicLevel.shared.value * 0.6 + CGFloat(loud) * 0.4
                }
            }
        } catch {
            Microphones.stop(engine)
            guard stays else {
                close("couldn't start: \(error.localizedDescription)")
                AppState.shared.tell("Couldn't use the microphone. Pick another one in Settings, under Microphone.")
                return
            }
            keeper.lost(now)
            if keeper.failures <= 3 { say("microphone didn't start (\(error.localizedDescription)), trying again") }
            AppState.shared.listening = true  // still on as far as you're concerned
            return
        }
        audio = engine
        if let old = watcher { NotificationCenter.default.removeObserver(old) }
        watcher = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine,
                                                         queue: .main) { [weak self] _ in self?.checkStillHearing() }
        let first = keeper.failures == 0 && openings == 0
        on = true
        keeper.opened(now)
        usingPicked = Microphones.picked.isEmpty || Microphones.all().contains { $0.id == Microphones.picked }
        peak = 0
        if first { AppState.shared.notice = "" }
        AppState.shared.listening = true
        if openings == 0 {
            say("microphone on (stays on: \(stays))")
        } else if keeper.failures < 4 {
            say("microphone back")
        }
        justOpened = openings == 0
        openings += 1
        nextRequest()
    }

    // MARK: staying on

    private func startHeartbeat() {
        openings = 0
        beats = 0
        useVocabulary = true
        if awake == nil {
            awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Listening")
        }
        heartbeat?.invalidate()
        let t = Timer(timeInterval: 0.5, repeats: true) { [weak self] _ in self?.beat() }
        RunLoop.main.add(t, forMode: .common)  // keeps going while a menu is open
        heartbeat = t
    }

    private func beat() {
        beats += 1
        switch keeper.check(now) {
        case .nothing: break
        case .openMic: startAudio()
        case .startSpeech: nextRequest()
        case .dropMic: loseMic("no sound is coming in")
        }
        // The microphone you picked was plugged back in: return to it between sentences.
        if beats % 6 == 0, on, stays, !usingPicked, text.isEmpty,
           Microphones.all().contains(where: { $0.id == Microphones.picked }) {
            microphoneChanged()
        }
        let trouble = keeper.trouble
        if AppState.shared.micTrouble != trouble { AppState.shared.micTrouble = trouble }
    }

    /// It stopped by itself. Reconnect, unless it was only on while you held the key.
    private func loseMic(_ why: String) {
        guard stays else {
            close(why)
            AppState.shared.tell("The microphone stopped. Hold \(TalkKey.label) to try again.")
            return
        }
        // A closed lid cuts the built-in microphone for as long as it's closed. The log needs that once, not all day.
        if keeper.failures < 3 { say("microphone lost: \(why). Reconnecting") }
        if keeper.failures == 3 { say("microphone still gone. Trying quietly until it's back (is the lid closed?)") }
        letGo()
        keeper.lost(now)
    }

    /// Close the microphone and settle whatever was being said.
    private func letGo() {
        endTimers()
        settle()
        session += 1
        task?.cancel()
        task = nil
        feed.clear()
        stopAudio()
        on = false
        AppState.shared.heard = ""
    }

    /// A complete command goes ahead. A message, or half a sentence, doesn't: it could be cut short.
    private func settle() {
        guard !text.isEmpty else { return }
        if sentence.carriesYourWords || sentence.trailsOff || probablyNotForUs {
            AppState.shared.dropLive()
        } else if AppState.shared.busyWithAnother {
            AppState.shared.submit(text, sure: sure)
        } else {
            move(to: 2)
            AppState.shared.sealLive()
        }
        text = ""
        sentWords = ""
    }

    /// Someone is clearly talking but no words come out: the recognizer is stuck. Start it over.
    private func checkRecognizer(_ loud: Float, seconds: Double) {
        guard on, text.isEmpty, latest.isEmpty else {
            talking = 0
            return
        }
        if loud > 0.06 { talking += seconds }
        if talking > 3 {
            say("recognizer heard sound but no words, restarting it")
            nextRequest()
        }
    }

    private func stopAudio() {
        if let old = watcher { NotificationCenter.default.removeObserver(old) }
        watcher = nil
        if let engine = audio { Microphones.stop(engine) }
        audio = nil
    }

    /// macOS says the sound setup changed. That's often harmless, so only restart if the microphone stopped.
    private func checkStillHearing() {
        let engine = audio
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
            guard self.on, let engine = engine, engine === self.audio, !engine.isRunning else { return }
            self.loseMic("macOS changed the sound setup")
        }
    }

    /// Another microphone was picked or plugged in: carry on with that one.
    func microphoneChanged() {
        guard on else { return }  // if it's reconnecting, it will use the new one anyway
        say("microphone changed")
        letGo()
        keeper.reopen(now)
    }

    func close(_ why: String) {
        say("microphone off (\(why))")
        letGo()
        keeper.turnOff()
        heartbeat?.invalidate()
        heartbeat = nil
        if let a = awake { ProcessInfo.processInfo.endActivity(a) }
        awake = nil
        stays = false
        AppState.shared.staysOn = false
        AppState.shared.micTrouble = ""
        AppState.shared.listening = false
        HUD.shared.hide(after: 0.4)
    }

    // MARK: hearing one request

    private func nextRequest() {
        guard on else { return }
        endTimers()
        task?.cancel()
        session += 1
        // On-device recognition can work even when macOS reports it as unavailable, so just try it.
        guard let recognizer = recognizer, recognizer.isAvailable || recognizer.supportsOnDeviceRecognition else {
            guard stays else {
                close("speech recognition unavailable")
                AppState.shared.tell("Speech recognition isn't available right now. Check your internet or the Mac's language settings.")
                return
            }
            speechFailed("unavailable", after: 0)
            return
        }
        let mine = session
        let started = Date()
        let req = SFSpeechAudioBufferRecognitionRequest()
        req.shouldReportPartialResults = true
        if useVocabulary { req.contextualStrings = Self.vocabulary() }
        if recognizer.supportsOnDeviceRecognition { req.requiresOnDeviceRecognition = true }
        text = ""
        latest = ""
        earlier = ""
        skip = 0
        rawCount = 0
        sentRaw = 0
        calledOverSound = false
        maybeSound = false
        lettingGo = false
        logged = false
        talking = 0
        sentWords = ""
        phase = 0
        sure = keyHeld
        AppState.shared.heard = ""
        feed.set(req)
        keeper.speechBegan()
        task = recognizer.recognitionTask(with: req) { result, error in
            DispatchQueue.main.async {
                guard mine == self.session else { return }
                if let result = result {
                    let words = result.bestTranscription.formattedString
                    if !words.isEmpty { self.keeper.speechWorked() }
                    self.take(words)
                    if result.isFinal {
                        if self.text.isEmpty && self.stays {
                            return self.speechFailed("ended without words", after: Date().timeIntervalSince(started))
                        }
                        return self.endRequest()
                    }
                }
                if let error = error as NSError? { self.recognizerEnded(error, after: Date().timeIntervalSince(started)) }
            }
        }
    }

    /// The recognizer gives up after a long silence, or fails. Staying on means starting it again.
    private func recognizerEnded(_ error: NSError, after seconds: Double) {
        if !text.isEmpty || !stays { return endRequest() }
        let why = "\(error.domain) \(error.code) \(error.localizedDescription)"
        if lastError != error.code {
            lastError = error.code
            say("speech restarted after \(String(format: "%.1f", seconds))s: \(why)")
        }
        speechFailed(why, after: seconds)
    }

    /// Start recognition again: at once after a normal end, and after a growing wait if it keeps failing.
    private func speechFailed(_ why: String, after seconds: Double) {
        feed.hold()  // what you say meanwhile is kept for the next one
        session += 1
        keeper.speechEnded(now, after: seconds)
        let count = keeper.speechFailures
        if count == 2 { useVocabulary = false }  // in case the word hints are the problem
        if count > 0 && count % 4 == 0 {
            if count == 4 { say("speech keeps failing, starting a new recognizer: \(why)") }
            recognizer = SFSpeechRecognizer()
        }
        guard count == 0 else { return }  // the heartbeat tries again when it's time
        let mine = session
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) {
            if mine == self.session { self.nextRequest() }
        }
    }

    /// Keep everything said. After a pause the recognizer may report only the new words, or nothing at all.
    private func take(_ raw: String) {
        let new = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !new.isEmpty else { return }
        // The new part can begin with the same words ("can you... can you..."), so a pause counts too.
        let paused = Date().timeIntervalSince(changed) > 0.6
        let restarted = !latest.isEmpty && new.count < latest.count / 2
            && (paused || new.lowercased().split(separator: " ").first != latest.lowercased().split(separator: " ").first)
        if restarted { earlier = (earlier + " " + latest).trimmingCharacters(in: .whitespaces) }
        latest = new
        var words = (earlier + " " + new).split(separator: " ").dropFirst(skip).map(String.init)
        rawCount = words.count
        // "Hey Halo, ..." means it's for us. The name itself isn't part of the request.
        if let request = Sentence.afterName(words, anywhere: calledOverSound || (!sure && soundIsPlaying())) {
            if !calledOverSound && soundIsPlaying() {
                calledOverSound = true
                // The song goes on after your request, so don't wait for a silence that won't come.
                let mine = session
                DispatchQueue.main.asyncAfter(deadline: .now() + 3.5) { if mine == self.session { self.endRequest() } }
            }
            sure = true
            words = request
        }
        let now = words.joined(separator: " ")
        guard now != text else { return }
        changed = Date()
        text = now
        if sentRaw == 0 && !logged {
            logged = true
            say("hearing words (named: \(sure), speakers in use: \(soundIsPlaying()))")
        }
        // Speakers in use can mean a song, or just a paused tab holding them open: macOS can't say which. So
        // never drop what was heard. Only wait for the end of the sentence before acting on it, and let go of
        // speech that runs on without a pause, as songs and videos do.
        // The same goes for people talking near a microphone that's always on.
        maybeSound = !sure && (stays || soundIsPlaying())
        if maybeSound && words.count > 30 {
            say("let go of a long stretch without a pause")
            return nextRequest()
        }
        AppState.shared.heard = probablyNotForUs ? "" : text
        heardMore()
    }

    // MARK: how finished is the sentence?

    private var sentence: Sentence { Sentence(text) }
    private var sameAsSent: Bool { sentence.addsNothing(to: sentWords) }

    private static let places: [String] = ["youtube", "google", "gmail", "netflix", "twitter", "reddit"]
        + vocabulary().dropFirst(commonWords.count).map { $0.lowercased() }

    /// Without the name or the key, only words that sound like a request get through. A video, or a talk with a friend,
    /// is dropped here, before any model hears about it. Right after you click the mic it's less strict.
    private var probablyNotForUs: Bool {
        if sure { return false }
        return sentence.isSmallTalk || (maybeSound && !justOpened && !sentence.soundsLikeRequest(places: Self.places))
    }

    /// New words came in. Start on them after the briefest pause, or once a second while you keep going.
    private func heardMore() {
        endTimers()
        if lettingGo { return later(1.2) { self.nextRequest() } }
        guard !text.isEmpty else { return }
        if !sameAsSent { phase = 0 }
        let grown = text.split(separator: " ").count - sentWords.split(separator: " ").count
        if probablyNotForUs {
            // Probably not for us: the timers below pass it on once there's a pause.
        } else if sentence.isHalf && text.split(separator: " ").count <= 4 {
            // Nothing to start on yet.
        } else if grown >= 3 && Date().timeIntervalSince(sentAt) > 1.0 { pass() } else { later(0.25) { self.pass() } }
        if keyHeld { return }  // only letting go ends the sentence
        let wait = sentence.patience
        if !probablyNotForUs && !sentence.isHalf { later(wait.draft) { self.move(to: 1) } }
        later(wait.finish) { self.endRequest() }
    }

    private func later(_ seconds: Double, _ act: @escaping () -> Void) {
        let mine = session
        let work = DispatchWorkItem { if mine == self.session { act() } }
        timers.append(work)
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }

    private func endTimers() {
        timers.forEach { $0.cancel() }
        timers = []
    }

    /// Hand the words so far to the engine, unless it's busy with something else: then they wait.
    private func pass() {
        guard !sameAsSent, !text.isEmpty else { return }
        if AppState.shared.busyWithAnother { return }
        sentWords = text
        sentRaw = rawCount
        sentAt = Date()
        seq += 1
        AppState.shared.hear(text, seq: seq, phase: phase, sure: sure)
    }

    private func move(to next: Int) {
        phase = next
        if !sameAsSent {
            pass()
        } else {
            Engine.post("phase", ["seq": seq, "phase": next])
        }
    }

    /// The sentence is over: let the engine finish it, or line it up behind what's running.
    private func endRequest() {
        endTimers()
        if text.isEmpty {
            if !stays {
                say("heard nothing · loudest \(peak)")
                let silent = peak < 0.0005
                close("heard nothing")
                AppState.shared.tell(silent
                    ? "The microphone is silent. Pick another one in Settings, under Microphone."
                    : "I didn't catch any words. Try again a little louder.")
            } else {
                nextRequest()
            }
            return
        }
        if sentence.isHalf && !keyHeld && !sure {
            say("let go of half a sentence")
            AppState.shared.dropLive(quietly: true)
            AppState.shared.passOver(text)
        } else if probablyNotForUs {
            say("let go of words that didn't sound like a request")
            if sentence.nearlyARequest { AppState.shared.passOver(text) }
        } else if AppState.shared.busyWithAnother {
            AppState.shared.submit(text, sure: sure)
        } else {
            move(to: 2)
            AppState.shared.sealLive()
        }
        justOpened = false
        text = ""  // handed over: closing must not do it again
        if stays { nextRequest() } else { close("said one thing") }
    }

    /// What was said couldn't be carried out. Let the rest of the sentence go by, or each new word would fail again.
    func failed() {
        guard on else { return }
        endTimers()
        guard stays else { return close("it failed") }
        lettingGo = true
        later(1.2) { self.nextRequest() }
    }

    /// The request being spoken has been carried out already. Anything said after it is a new one.
    func handled() {
        guard on else { return }
        if sameAsSent {
            endTimers()
            text = ""
            if stays { nextRequest() } else if !keyHeld { close("said one thing") }
        } else {
            skip += sentRaw
            sentWords = ""
        }
    }

    private static let commonWords = ["Halo", "Hey Halo", "Halo Jump", "play it", "pause it", "stop it", "open", "send it"]

    /// Your app names and common commands, so "Spotify" and "pause it" are heard as such.
    private static func vocabulary() -> [String] {
        let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".halojump/apps.json")
        let json = (try? Data(contentsOf: url)).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
        let names = (json?["apps"] as? [[String: Any]] ?? []).compactMap { $0["name"] as? String }
        return commonWords + Array(names.prefix(90))
    }
}
