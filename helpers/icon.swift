// Daypad uygulama ikonu: yuvarlatılmış kare, yeşil→turkuaz gradyan, beyaz klasör + yıldız. Kullanım: icon <çıktı.png>
import AppKit

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon.png"
let S: CGFloat = 1024
let img = NSImage(size: NSSize(width: S, height: S))
img.lockFocus()
let ctx = NSGraphicsContext.current!.cgContext
let inset: CGFloat = 100
let r = CGRect(x: inset, y: inset, width: S - 2 * inset, height: S - 2 * inset)
let path = CGPath(roundedRect: r, cornerWidth: 185, cornerHeight: 185, transform: nil)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -14), blur: 30, color: NSColor.black.withAlphaComponent(0.28).cgColor)
ctx.addPath(path); ctx.setFillColor(NSColor.white.cgColor); ctx.fillPath()
ctx.restoreGState()
ctx.saveGState(); ctx.addPath(path); ctx.clip()
let g = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(),
                   colors: [NSColor(red: 0.49, green: 0.71, blue: 0.09, alpha: 1).cgColor,
                            NSColor(red: 0.06, green: 0.55, blue: 0.53, alpha: 1).cgColor] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(g, start: CGPoint(x: inset, y: S - inset), end: CGPoint(x: S - inset, y: inset), options: [])
ctx.restoreGState()
// klasör
let fx: CGFloat = 270, fy: CGFloat = 300, fw: CGFloat = 484, fh: CGFloat = 360
let folder = CGMutablePath()
folder.move(to: CGPoint(x: fx, y: fy + 30))
folder.addLine(to: CGPoint(x: fx, y: fy + fh - 20))
folder.addQuadCurve(to: CGPoint(x: fx + 30, y: fy + fh + 10), control: CGPoint(x: fx, y: fy + fh + 10))
folder.addLine(to: CGPoint(x: fx + 170, y: fy + fh + 10))
folder.addLine(to: CGPoint(x: fx + 215, y: fy + fh - 40))
folder.addLine(to: CGPoint(x: fx + fw - 30, y: fy + fh - 40))
folder.addQuadCurve(to: CGPoint(x: fx + fw, y: fy + fh - 70), control: CGPoint(x: fx + fw, y: fy + fh - 40))
folder.addLine(to: CGPoint(x: fx + fw, y: fy + 30))
folder.addQuadCurve(to: CGPoint(x: fx + fw - 30, y: fy), control: CGPoint(x: fx + fw, y: fy))
folder.addLine(to: CGPoint(x: fx + 30, y: fy))
folder.addQuadCurve(to: CGPoint(x: fx, y: fy + 30), control: CGPoint(x: fx, y: fy))
ctx.addPath(folder); ctx.setFillColor(NSColor.white.withAlphaComponent(0.96).cgColor); ctx.fillPath()
// yıldız (düzen)
let cx = fx + fw / 2, cy = fy + fh / 2 - 25, R: CGFloat = 92, rr: CGFloat = 26
let star = CGMutablePath()
for i in 0..<8 {
    let a = CGFloat(i) * .pi / 4 + .pi / 2
    let rad = i % 2 == 0 ? R : rr
    let p = CGPoint(x: cx + cos(a) * rad, y: cy + sin(a) * rad)
    if i == 0 { star.move(to: p) } else { star.addLine(to: p) }
}
star.closeSubpath()
ctx.addPath(star); ctx.setFillColor(NSColor(red: 0.06, green: 0.55, blue: 0.53, alpha: 1).cgColor); ctx.fillPath()
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
