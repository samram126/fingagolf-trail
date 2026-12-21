import CoreGraphics
import UIKit

/// Draws the trail straight onto the camera frame, so what's on screen and
/// what's recorded are the same picture. Only measured points are joined;
/// frames where the ball was predicted but not seen leave a gap.
enum TrailPainter {
    static func draw(base: UnsafeMutableRawPointer, width: Int, height: Int, bytesPerRow: Int,
                     segments: [[NSValue]], state: String, tracker: FTTracker, color: CGColor) {
        let info = CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        guard let ctx = CGContext(data: base, width: width, height: height, bitsPerComponent: 8,
                                  bytesPerRow: bytesPerRow, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: info) else { return }
        // tracker coordinates have y going down
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: 1, y: -1)
        let lw = max(2.0, CGFloat(max(width, height)) * 0.0085)   // "medium", as in the offline trail
        ctx.setLineWidth(lw)
        ctx.setLineCap(.round)
        ctx.setLineJoin(.round)
        ctx.setStrokeColor(color)
        ctx.setFillColor(color)
        ctx.setShouldAntialias(true)
        var last: CGPoint?
        for seg in segments {
            let pts = smooth(seg.map { $0.cgPointValue })
            if pts.count >= 2 {
                ctx.beginPath()
                ctx.addLines(between: pts)
                ctx.strokePath()
            }
            if let p = pts.last { last = p }
        }
        if state == "TRACKING", let p = last {
            let r = lw * 1.2
            ctx.fillEllipse(in: CGRect(x: p.x - r, y: p.y - r, width: 2 * r, height: 2 * r))
        }
        var x = 0.0, y = 0.0
        var measured: ObjCBool = false
        if state == "UNCERTAIN", tracker.currentX(&x, y: &y, measured: &measured) {
            // where the tracker expects the ball: shown as a question, never as line
            let r = lw * 3
            ctx.setStrokeColor(UIColor(red: 1, green: 0.86, blue: 0, alpha: 1).cgColor)
            ctx.setLineWidth(2)
            ctx.strokeEllipse(in: CGRect(x: x - r, y: y - r, width: 2 * r, height: 2 * r))
        }
    }

    /// Light 3-point smoothing of interior points (ends kept).
    static func smooth(_ p: [CGPoint]) -> [CGPoint] {
        guard p.count >= 3 else { return p }
        var out = [p[0]]
        for i in 1..<(p.count - 1) {
            out.append(CGPoint(x: (p[i - 1].x + 2 * p[i].x + p[i + 1].x) / 4,
                               y: (p[i - 1].y + 2 * p[i].y + p[i + 1].y) / 4))
        }
        out.append(p[p.count - 1])
        return out
    }
}
