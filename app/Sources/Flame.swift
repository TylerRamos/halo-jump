// The logo as a template image, so macOS can tint it for the menu bar. Same outline as scripts/draw_logo.py.

import AppKit

enum Flame {
    /// `lit` fills it in: something is running.
    static func menuIcon(lit: Bool) -> NSImage {
        let image = NSImage(size: NSSize(width: 18, height: 18), flipped: true) { _ in
            let fit = NSAffineTransform()
            fit.scale(by: 0.18)
            fit.concat()
            NSColor.black.setStroke()
            NSColor.black.setFill()

            let ring = NSBezierPath(ovalIn: NSRect(x: 26, y: 6, width: 48, height: 15))
            ring.lineWidth = 6
            ring.stroke()

            let place = NSAffineTransform()
            place.translateX(by: 12, yBy: 25)
            place.scale(by: 0.76)
            place.concat()
            let flame = path(body)
            if !lit { flame.append(path(tongue)) }
            flame.windingRule = .evenOdd
            flame.fill()
            return true
        }
        image.isTemplate = true
        return image
    }

    // Each row after the first is a curve: two control points and where it ends.
    private static let body: [[CGFloat]] = [
        [54, 4], [57, 20, 72, 28, 78, 45], [86, 68, 72, 93, 48, 94], [26, 95, 13, 78, 16, 58], [18, 45, 27, 38, 30, 26],
        [36, 31, 39, 36, 40, 43], [49, 34, 55, 20, 54, 4]]
    private static let tongue: [[CGFloat]] = [
        [51, 48], [53, 58, 62, 62, 62, 74], [62, 83, 56, 88, 49, 88], [41, 88, 35, 82, 36, 73], [37, 66, 42, 63, 43, 56],
        [46, 58, 48, 60, 49, 63], [51, 58, 52, 53, 51, 48]]

    private static func path(_ rows: [[CGFloat]]) -> NSBezierPath {
        let p = NSBezierPath()
        p.move(to: NSPoint(x: rows[0][0], y: rows[0][1]))
        for r in rows.dropFirst() {
            p.curve(to: NSPoint(x: r[4], y: r[5]), controlPoint1: NSPoint(x: r[0], y: r[1]), controlPoint2: NSPoint(x: r[2], y: r[3]))
        }
        p.close()
        return p
    }
}
