// Which microphones there are, and getting sound out of the picked one.

import AVFoundation
import Combine
import CoreAudio
import Speech

struct Microphone: Identifiable, Equatable {
    let id: String  // stays the same when it's unplugged and plugged back in
    let name: String
    let device: AudioDeviceID
}

enum Microphones {
    private static let key = "microphone"

    /// Empty means "whatever the Mac is using".
    static var picked: String {
        get { UserDefaults.standard.string(forKey: key) ?? "" }
        set { UserDefaults.standard.set(newValue, forKey: key) }
    }

    static func all() -> [Microphone] {
        var which = address(kAudioHardwarePropertyDevices)
        var size = UInt32(0)
        let system = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(system, &which, 0, nil, &size) == noErr else { return [] }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(system, &which, 0, nil, &size, &ids) == noErr else { return [] }
        return ids.compactMap { d in
            guard hears(d), let id = text(d, kAudioDevicePropertyDeviceUID), let name = text(d, kAudioObjectPropertyName),
                  !id.hasPrefix("CADefaultDeviceAggregate") else { return nil }
            return Microphone(id: id, name: name, device: d)
        }
    }

    /// Point an engine at the picked microphone. If it's unplugged, the Mac's own choice is used.
    static func use(in engine: AVAudioEngine) {
        guard !picked.isEmpty, let mic = all().first(where: { $0.id == picked }), let unit = engine.inputNode.audioUnit else { return }
        var device = mic.device
        let status = AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0,
                                          &device, UInt32(MemoryLayout<AudioDeviceID>.size))
        if status != noErr { say("couldn't switch to the picked microphone (\(status))") }
    }

    /// Start sending an engine's microphone to `each`, with how loud it is from 0 to 1.
    static func start(_ engine: AVAudioEngine, each: @escaping (AVAudioPCMBuffer, Float) -> Void) throws {
        use(in: engine)
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw NSError(domain: "HaloJump", code: 1, userInfo: [NSLocalizedDescriptionKey: "no microphone found"])
        }
        // While macOS is switching microphones these can disagree, and tapping then crashes the app.
        guard input.inputFormat(forBus: 0).sampleRate == format.sampleRate else {
            throw NSError(domain: "HaloJump", code: 2, userInfo: [NSLocalizedDescriptionKey: "the microphone is still switching"])
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            var loud: Float = 0
            if let data = buffer.floatChannelData?[0], buffer.frameLength > 0 {
                var sum: Float = 0
                for i in 0..<Int(buffer.frameLength) { sum += data[i] * data[i] }
                loud = min(1, sqrt(sum / Float(buffer.frameLength)) * 9)
            }
            each(buffer, loud)
        }
        engine.prepare()
        try engine.start()
    }

    static func stop(_ engine: AVAudioEngine) {
        if engine.isRunning { engine.stop() }
        engine.inputNode.removeTap(onBus: 0)
    }

    private static func address(_ what: AudioObjectPropertySelector,
                                _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: what, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    private static func hears(_ d: AudioDeviceID) -> Bool {
        var streams = address(kAudioDevicePropertyStreams, kAudioDevicePropertyScopeInput)
        var size = UInt32(0)
        return AudioObjectGetPropertyDataSize(d, &streams, 0, nil, &size) == noErr && size > 0
    }

    private static func text(_ d: AudioDeviceID, _ what: AudioObjectPropertySelector) -> String? {
        var which = address(what)
        var value: Unmanaged<CFString>? = nil
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(d, &which, 0, nil, &size, &value) == noErr else { return nil }
        return value?.takeRetainedValue() as String?
    }
}

/// Shows that the picked microphone hears you. Runs only while its settings page is open.
final class MicTest: ObservableObject {
    @Published var level: CGFloat = 0
    @Published var problem = ""
    private var engine: AVAudioEngine? = nil
    private var borrowing = false

    /// Listening was turned on or off while the page is open.
    var outOfDate: Bool { borrowing != Listener.shared.isOn }

    func start() {
        stop()
        // Opening the microphone a second time can knock out the first, so share it when it's already on.
        borrowing = Listener.shared.isOn
        if borrowing {
            problem = ""
            Listener.shared.onLevel = { [weak self] loud in
                guard let self = self else { return }
                self.level = self.level * 0.6 + CGFloat(loud) * 0.4
            }
            return
        }
        guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
            problem = "Allow the microphone on the Permissions page first."
            return
        }
        let e = AVAudioEngine()
        do {
            try Microphones.start(e) { _, loud in
                DispatchQueue.main.async { self.level = self.level * 0.6 + CGFloat(loud) * 0.4 }
            }
            engine = e
            problem = ""
        } catch {
            problem = "Can't use this microphone: \(error.localizedDescription)."
        }
    }

    func stop() {
        if let e = engine { Microphones.stop(e) }
        engine = nil
        Listener.shared.onLevel = nil
        level = 0
    }
}

/// Where the microphone's sound goes. Swapped between requests while the microphone stays on.
final class SpeechFeed {
    private let lock = NSLock()
    private var target: SFSpeechAudioBufferRecognitionRequest?
    private var held: [AVAudioPCMBuffer] = []  // heard while the recognizer was restarting
    private var heldSeconds = 0.0

    /// What was said during the switch goes to the new request first, so no words are lost.
    func set(_ request: SFSpeechAudioBufferRecognitionRequest) {
        lock.lock()
        held.forEach { request.append($0) }
        held = []
        heldSeconds = 0
        target = request
        lock.unlock()
    }

    /// The recognizer stopped: hold on to the sound until there's a new one.
    func hold() {
        lock.lock()
        target = nil
        lock.unlock()
    }

    func clear() {
        lock.lock()
        target = nil
        held = []
        heldSeconds = 0
        lock.unlock()
    }

    func add(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        if let target = target {
            target.append(buffer)
        } else {
            held.append(buffer)
            heldSeconds += Self.seconds(buffer)
            while heldSeconds > 3, let first = held.first {
                heldSeconds -= Self.seconds(first)
                held.removeFirst()
            }
        }
        lock.unlock()
    }

    private static func seconds(_ b: AVAudioPCMBuffer) -> Double {
        Double(b.frameLength) / max(b.format.sampleRate, 1)
    }
}

/// Is the Mac playing sound right now? Then what the microphone hears may be a song or a video.
func soundIsPlaying() -> Bool {
    var device = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    var which = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
                                           mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &which, 0, nil, &size, &device) == noErr else { return false }
    var running = UInt32(0)
    size = UInt32(MemoryLayout<UInt32>.size)
    which.mSelector = kAudioDevicePropertyDeviceIsRunningSomewhere
    guard AudioObjectGetPropertyData(device, &which, 0, nil, &size, &running) == noErr else { return false }
    return running != 0
}
