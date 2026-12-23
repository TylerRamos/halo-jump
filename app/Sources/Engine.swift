// Talks to the engine (`halojump serve`) on 127.0.0.1, with the token in ~/.halojump/server.token.

import AppKit

private let logTime: DateFormatter = {
    let f = DateFormatter()
    f.dateFormat = "MM-dd HH:mm:ss"
    return f
}()

func say(_ text: String) {
    let line = "[halojump-app] \(logTime.string(from: Date())) \(text)\n"
    FileHandle.standardError.write(line.data(using: .utf8)!)
    let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".halojump/app.log")
    if let h = try? FileHandle(forWritingTo: url) {
        h.seekToEndOfFile()
        h.write(line.data(using: .utf8)!)
        try? h.close()
    } else {
        try? line.write(to: url, atomically: true, encoding: .utf8)
    }
}

enum Engine {
    static var port: String { ProcessInfo.processInfo.environment["HALO_PORT"] ?? "8765" }

    static var token: String {
        let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".halojump/server.token")
        let text = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func request(_ path: String, body: [String: Any]? = nil, timeout: TimeInterval = 600) -> URLRequest {
        var r = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/\(path)")!)
        r.httpMethod = body == nil ? "GET" : "POST"
        r.timeoutInterval = timeout
        r.setValue(token, forHTTPHeaderField: "X-Halo-Token")
        if let body = body {
            r.httpBody = try? JSONSerialization.data(withJSONObject: body)
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return r
    }

    static func post(_ path: String, _ body: [String: Any]) {
        URLSession.shared.dataTask(with: request(path, body: body, timeout: 5)).resume()
    }

    /// One small JSON request. The answer arrives on the main thread; nil means the engine didn't reply.
    static func call(_ path: String, body: [String: Any]? = nil, timeout: TimeInterval = 5,
                     _ done: @escaping ([String: Any]?) -> Void) {
        URLSession.shared.dataTask(with: request(path, body: body, timeout: timeout)) { data, _, _ in
            let json = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            DispatchQueue.main.async { done(json) }
        }.resume()
    }

    static func health(_ done: @escaping ([String: Any]?) -> Void) {
        URLSession.shared.dataTask(with: request("health", timeout: 2)) { data, resp, _ in
            var info: [String: Any]? = nil
            if let data = data, (resp as? HTTPURLResponse)?.statusCode == 200 {
                info = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            }
            DispatchQueue.main.async { done(info) }
        }.resume()
    }
}
