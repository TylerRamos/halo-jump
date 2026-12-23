// What can be told from the words alone: is this for us, is it a request, is it finished?
// No Mac frameworks here, so scripts/test_app.sh can check it.

import Foundation

struct Sentence {
    let text: String
    let words: [String]  // lowercase, no punctuation

    init(_ text: String) {
        self.text = text
        words = text.lowercased().split(separator: " ").map { $0.trimmingCharacters(in: .punctuationCharacters) }
    }

    // MARK: the name

    /// "Hey Halo, play some jazz" -> "play some jazz". Nil if the name wasn't used to call us.
    ///
    /// At the start, "Halo" is enough. Later on, after someone else's words from a song or video, it takes
    /// "hey Halo" or "Halo Jump", because Halo is also a word: "play Halo by Beyoncé".
    static func afterName(_ said: [String], anywhere: Bool) -> [String]? {
        let plain = said.map { $0.lowercased().trimmingCharacters(in: .punctuationCharacters) }
        let greetings: Set<String> = ["hey", "ok", "okay", "hi", "yo"]
        func rest(from name: Int) -> [String] {
            let full = name + 1 < plain.count && plain[name + 1] == "jump"
            return Array(said.dropFirst(name + (full ? 2 : 1)))
        }
        if let at = plain.prefix(3).firstIndex(of: "halo"), plain[..<at].allSatisfy(greetings.contains) { return rest(from: at) }
        guard anywhere else { return nil }
        let called = plain.indices.last { i in
            plain[i] == "halo" && ((i > 0 && greetings.contains(plain[i - 1])) || (i + 1 < plain.count && plain[i + 1] == "jump"))
        }
        return called.map(rest(from:))
    }

    // MARK: is it finished?

    /// Stopped on a word that usually has another one after it.
    var trailsOff: Bool {
        guard let last = words.last else { return false }
        return Self.leadsOn.contains(last) || Self.needsAnObject.contains(last)
    }

    /// "Can you play" isn't a request yet: the point of it is still coming. "Play" alone is (it means resume).
    var isHalf: Bool {
        guard words.count > 1, let last = words.last else { return false }
        return Self.needsAnObject.contains(last)
    }

    /// Seconds of quiet before starting on what can be redone, and before calling the request finished.
    /// Starting early is free: if more words come, it starts over with them.
    var patience: (draft: Double, finish: Double) {
        if isHalf { return (5, 5) }  // thinking of the rest
        if carriesYourWords { return trailsOff ? (2.2, 3.2) : (0.6, 2.0) }
        return trailsOff ? (2.2, 2.2) : (0.45, 0.8)
    }

    /// Nothing new since `sent`? Adding "please" doesn't change a request, so it isn't worth starting over for.
    /// In a message those words may be part of it, so there they count.
    func addsNothing(to sent: String) -> Bool {
        if text == sent { return true }
        guard !sent.isEmpty, !carriesYourWords else { return false }
        var mine = words
        while let last = mine.last, ["please", "thanks"].contains(last) { mine.removeLast() }
        return mine == Sentence(sent).words
    }

    private static let needsAnObject: Set<String> = [
        "play", "the", "a", "an", "to", "by", "for", "with", "and", "or", "my", "message", "saying", "from", "of", "then", "can",
        "you", "some", "search", "open", "called"]
    private static let leadsOn: Set<String> = [
        "text", "email", "send", "find", "call", "tell", "on", "in", "at", "that", "this", "please", "um", "uh", "mean", "actually",
        "wait", "up", "look", "about", "like", "is", "are", "what", "how"]

    // MARK: what kind is it?

    /// Requests that carry your own words to someone or somewhere. Cutting those short does real harm.
    var carriesYourWords: Bool { !Self.carrying.isDisjoint(with: words) }

    private static let carrying: Set<String> = [
        "message", "text", "email", "mail", "reply", "tell", "send", "post", "comment", "say", "saying", "write", "note", "type",
        "tweet", "dm", "ask", "remind"]

    /// Hello, yeah, lol. Never a request, whoever it was meant for.
    var isSmallTalk: Bool { !words.isEmpty && words.allSatisfy(Self.chatter.contains) }

    /// Does it open the way people ask a computer for things? "Can you play..." and "open Chrome" do. "I like that",
    /// "let's play" and "you look good" are people talking to each other.
    func soundsLikeRequest(places: [String]) -> Bool {
        if isSmallTalk { return false }
        var rest = Array(words.drop { Self.leadIn.contains($0) })
        if rest.count >= 3, ["can", "could", "would", "will"].contains(rest[0]), rest[1] == "you" {
            if Self.askedOfPeople.contains(rest[2]) { return false }
            rest = Array(rest.dropFirst(2).drop { Self.leadIn.contains($0) })
            return !rest.isEmpty
        }
        if rest.count >= 5, rest[0] == "i", ["want", "need"].contains(rest[1]), rest[2] == "you", rest[3] == "to" {
            rest = Array(rest.dropFirst(4))
        }
        if rest.count >= 4, Array(rest.prefix(3)) == ["go", "ahead", "and"] { rest = Array(rest.dropFirst(3)) }
        guard let first = rest.first else { return false }
        let next = rest.count > 1 ? rest[1] : ""
        if let needed = Self.onlyWith[first] {
            if needed.contains(next) { return true }
        } else if Self.asking.contains(first) {
            return true
        }
        if Self.wondering.contains(first), !Self.facts.isDisjoint(with: rest) { return true }  // "what's the weather"
        // "...rain sounds on YouTube": the first word may be missed or misheard, but the app gives it away.
        guard rest.count <= 12, let on = rest.lastIndex(where: { ["on", "in", "using"].contains($0) }) else { return false }
        let place = rest[(on + 1)...].joined(separator: " ")
        return !place.isEmpty && places.contains { place.hasPrefix($0) }
    }

    /// Close enough to a request to be worth asking "Not for me?". Everything else is let go without a word.
    var nearlyARequest: Bool {
        words.count >= 3 && words.count <= 15 && words.contains { Self.asking.contains($0) && Self.onlyWith[$0] == nil }
    }

    private static let chatter: Set<String> = [
        "hello", "hi", "hey", "yo", "yeah", "yep", "yes", "no", "nah", "nope", "ok", "okay", "oh", "ah", "um", "uh", "hmm", "mm", "mhm",
        "lol", "haha", "ha", "wow", "bro", "dude", "man", "what", "huh", "right", "sure", "cool", "nice", "good", "great", "true",
        "thanks", "thank", "you", "bye", "goodbye", "alright", "well", "so", "like", "i", "see", "know", "mean", "sorry", "please", "damn"]
    private static let leadIn: Set<String> = [
        "please", "hey", "hi", "hello", "yo", "ok", "okay", "now", "then", "and", "also", "just", "no", "wait", "actually", "alright", "so"]
    /// "Can you hear me", "can you believe that": asked of the people in the room, or on the call.
    private static let askedOfPeople: Set<String> = [
        "hear", "see", "believe", "imagine", "guys", "not", "chill", "come", "relax", "shut", "wait", "even", "feel", "eat", "drive", "walk"]
    /// Words that start requests and small talk alike. What follows tells them apart.
    private static let onlyWith: [String: Set<String>] = [
        "like": ["this"], "look": ["up", "for"], "back": [""], "get": ["me", "my", "directions"], "take": ["a", "me"], "give": ["me"],
        "go": ["to", "back", "on", "forward"], "do": ["it", "that", "this"], "hit": ["play", "enter", "the", "next", "send"],
        "check": ["my", "the", "for", "if"], "make": ["a", "the", "it", "this", "my"], "stop": ["", "it", "the", "this", "playing", "listening"],
        "next": ["", "song", "video", "track", "page", "one"], "show": ["me", "my", "the"], "run": ["the", "this", "my", "a"],
        "read": ["this", "the", "my", "it"], "put": ["on", "the", "my", "it"], "watch": ["the", "a", "my"], "call": ["my"],
        "bring": ["up", "back"], "pull": ["up"], "order": ["a", "my", "me", "the"], "record": ["this", "my", "the", "a"]]
    private static let wondering: Set<String> = ["what", "what's", "whats", "how", "how's", "when", "when's", "who's"]
    private static let facts: Set<String> = [
        "weather", "time", "date", "temperature", "battery", "score", "price", "cost", "costs", "calendar", "schedule", "playing", "song", "volume"]
    private static let asking: Set<String> = [
        "add", "back", "book", "bring", "call", "cancel", "check", "choose", "clear", "click", "close", "compare", "copy", "create", "delete",
        "dictate", "dm", "do", "download", "email", "fill", "find", "follow", "forward", "get", "give", "go", "google", "hide", "hit",
        "join", "launch", "like", "look", "louder", "lower", "make", "maximize", "message", "minimize", "move", "mute",
        "next", "open", "order", "paste", "pause", "pick", "play", "post", "press", "previous", "print", "pull", "put", "queue", "quieter",
        "quit", "raise", "read", "record", "refresh", "reload", "remind", "rename", "repeat", "reply", "restart", "resume", "run",
        "save", "schedule", "scroll", "search", "select", "send", "set", "share", "show", "shuffle", "skip", "start", "stop", "subscribe",
        "summarize", "switch", "take", "text", "translate", "turn", "type", "undo", "unmute", "volume", "watch", "write",
        "zoom"]
}
