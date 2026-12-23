// Run with: bash scripts/test_app.sh
// Checks the parts of the app that need no Mac frameworks: what words mean, and keeping the microphone alive.

struct Dice {  // the same rolls every time
    var state: UInt64
    mutating func roll() -> Double {
        state = state &* 6364136223846793005 &+ 1442695040888963407
        return Double(state >> 33) / Double(UInt64(1) << 31)
    }
}

var failed = 0
func expect(_ ok: Bool, _ what: String) {
    if !ok {
        failed += 1
        print("FAILED: \(what)")
    }
}

// MARK: words

func request(_ said: String, over sound: Bool = false) -> String? {
    Sentence.afterName(said.split(separator: " ").map(String.init), anywhere: sound)?.joined(separator: " ")
}
expect(request("Hey Halo, play some jazz") == "play some jazz", "the name isn't part of the request")
expect(request("Halo Jump open notes") == "open notes", "the full name works")
expect(request("la la baby Hey Halo pause it", over: true) == "pause it", "called over a song")
expect(request("play Halo by Beyonce") == nil, "a song called Halo")
expect(request("play Halo by Beyonce", over: true) == nil, "a song called Halo, over a song")
expect(request("open notes") == nil, "no name")

let places = ["youtube", "discord"]
for s in ["can you play jazz", "please open the door", "no, message Sam", "rain sounds on YouTube", "minimize this"] {
    expect(Sentence(s).soundsLikeRequest(places: places), "a request: \(s)")
}
for s in ["can you go on my Uber Eats account", "Can you select Robin Lee", "no go back to chrome", "go back", "do it again",
          "I want you to open Notes", "go ahead and close Discord", "what's the weather", "turn it up", "stop", "okay so play jazz"] {
    expect(Sentence(s).soundsLikeRequest(places: places), "a request: \(s)")
}
for s in ["About", "Barnes & Noble", "so we were playing outside", "", "the weather on Tuesday", "Hello", "OK", "yeah no", "I like that",
          "you look good", "let's play", "so he's actually like all my friends list", "can you hear me", "can you believe it", "do you know him",
          "I get it", "like he said", "get out", "what's up", "I can tell", "stop doing that bro", "look at that"] {
    expect(!Sentence(s).soundsLikeRequest(places: places), "not a request: \(s)")
}
for s in ["Hello", "oh okay", "yeah", "nice bro"] { expect(Sentence(s).isSmallTalk && !Sentence(s).nearlyARequest, "small talk: \(s)") }
for s in ["play jazz", "stop", "pause"] { expect(!Sentence(s).isSmallTalk, "not small talk: \(s)") }
expect(Sentence("maybe you should open that").nearlyARequest, "worth asking about")
expect(!Sentence("we went to the store").nearlyARequest, "not worth asking about")
for s in ["can you play", "message Sam saying", "find flights to"] { expect(Sentence(s).isHalf, "half: \(s)") }
for s in ["play", "pause", "can you play jazz", "turn it up"] { expect(!Sentence(s).isHalf, "whole: \(s)") }
expect(Sentence("play jazz please").addsNothing(to: "play jazz"), "please changes nothing")
expect(!Sentence("message Sam thanks").addsNothing(to: "message Sam"), "in a message, thanks is the message")
expect(!Sentence("play jazz loudly").addsNothing(to: "play jazz"), "new words are new")
expect(Sentence("message Sam hello").patience.finish > Sentence("open notes").patience.finish, "messages get more time")

// MARK: the microphone

/// A pretend Mac. Runs the keeper for a while and does what it asks.
struct Mac {
    var keeper = MicKeeper()
    var now = 1000.0
    var micWorks = true, buffers = true, zeros = false, speechWorks = true
    var opens = 0

    mutating func run(_ seconds: Double) {
        let end = now + seconds
        while now < end {
            now += 0.5
            if keeper.open && buffers { keeper.buffer(now, allZero: zeros) }
            switch keeper.check(now) {
            case .openMic:
                opens += 1
                if micWorks { keeper.opened(now) } else { keeper.lost(now) }
            case .dropMic: keeper.lost(now)
            case .startSpeech:
                keeper.speechBegan()
                if !speechWorks { keeper.speechEnded(now, after: 0.1) }
            case .nothing: break
            }
        }
    }
    var listening: Bool { keeper.wanted && keeper.open && keeper.speech }
}

var m = Mac()
m.run(5)
expect(!m.listening && m.opens == 0, "stays off until turned on")
m.keeper.turnOn(m.now)
m.run(1)
expect(m.listening, "listens within a second")
m.run(3600)
expect(m.listening && m.opens == 1, "an hour in a quiet room changes nothing")

m.buffers = false
m.run(5)
m.buffers = true
m.run(6)
expect(m.listening, "sound stops without a word from macOS: comes back")

m.micWorks = false
m.keeper.lost(m.now)
let before = m.opens
m.run(600)
expect(m.keeper.wanted && !m.keeper.trouble.isEmpty, "ten minutes with no microphone: still trying, and says so")
expect(m.opens - before < 140, "doesn't hammer it")
m.micWorks = true
m.run(6)
expect(m.listening, "plugged back in: listening within 6 seconds")
m.run(15)
expect(m.keeper.trouble.isEmpty, "the warning goes away")

m.speechWorks = false
m.keeper.speechEnded(m.now, after: 0.1)
m.run(300)
expect(m.keeper.wanted && m.keeper.open && !m.keeper.trouble.isEmpty, "speech fails for five minutes: mic stays on")
m.speechWorks = true
m.run(6)
expect(m.listening, "speech comes back")

m.zeros = true
let quiet = m.opens
m.run(600)
expect(m.keeper.wanted && m.opens > quiet && m.opens - quiet < 15, "only zeros: retried, but not constantly")
m.zeros = false
m.run(90)
expect(m.listening, "sound again: listening")

m.now += 8 * 3600  // the Mac slept
m.run(6)
expect(m.listening, "listens after a night's sleep")
m.keeper.turnOff()
m.run(60)
expect(!m.listening && !m.keeper.open, "off means off")

for seed in 0..<5000 {
    var dice = Dice(state: UInt64(seed) &* 7919 &+ 1)
    var mac = Mac()
    mac.keeper.turnOn(mac.now)
    for _ in 0..<30 {
        mac.micWorks = dice.roll() > 0.3
        mac.buffers = dice.roll() > 0.2
        mac.zeros = dice.roll() < 0.1
        mac.speechWorks = dice.roll() > 0.3
        let event = dice.roll()
        if event < 0.15 { mac.keeper.lost(mac.now) }
        else if event < 0.3 { mac.keeper.reopen(mac.now) }
        else if event < 0.45 { mac.keeper.speechEnded(mac.now, after: dice.roll() * 3) }
        else if event < 0.5 { mac.now += 3600 }
        mac.run(dice.roll() * 20)
        if !mac.keeper.wanted { break }
    }
    mac.micWorks = true; mac.buffers = true; mac.zeros = false; mac.speechWorks = true
    mac.run(12)
    expect(mac.listening, "random failures, seed \(seed)")
}
print(failed == 0 ? "App tests passed." : "\(failed) checks failed.")
if failed > 0 { fatalError("app tests failed") }
