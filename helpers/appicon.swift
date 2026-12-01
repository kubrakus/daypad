// appicon <uygulama.app> <cikti.png> [boyut] — macOS'un gosterdigi uygulama ikonunu PNG olarak yazar.
import AppKit

let a = CommandLine.arguments
guard a.count >= 3 else { fputs("kullanim: appicon <app> <out.png> [size]\n", stderr); exit(2) }
let size = a.count > 3 ? (Double(a[3]) ?? 128) : 128
let img = NSWorkspace.shared.icon(forFile: a[1])
guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size),
                                 bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                 colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { exit(1) }
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
img.draw(in: NSRect(x: 0, y: 0, width: size, height: size))
NSGraphicsContext.restoreGraphicsState()
guard let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
do { try png.write(to: URL(fileURLWithPath: a[2])) } catch { exit(1) }
