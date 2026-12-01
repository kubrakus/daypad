// textract: stdin'den satir satir dosya yolu okur, her biri icin JSON satiri yazar:
//   {"path": "...", "text": "..."}
// PDF -> PDFKit, gorseller -> Vision OCR (tr + en). Hata olursa text bos doner.
import Foundation
import PDFKit
import Vision
import AppKit

let maxChars = 200_000
let imageExts: Set<String> = ["png", "jpg", "jpeg", "heic", "tiff", "tif", "gif", "bmp", "webp"]

func pdfText(_ url: URL) -> String {
    guard let doc = PDFDocument(url: url) else { return "" }
    var out = ""
    for i in 0..<min(doc.pageCount, 60) {
        if let s = doc.page(at: i)?.string { out += s + "\n" }
        if out.count > maxChars { break }
    }
    return out
}

func ocrText(_ url: URL) -> String {
    guard let img = NSImage(contentsOf: url),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return "" }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = true
    let supported = (try? req.supportedRecognitionLanguages()) ?? []
    req.recognitionLanguages = ["tr-TR", "en-US"].filter { supported.contains($0) }
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    do { try handler.perform([req]) } catch { return "" }
    return (req.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
}

let enc = JSONEncoder()
while let line = readLine() {
    let path = line.trimmingCharacters(in: .newlines)
    if path.isEmpty { continue }
    let url = URL(fileURLWithPath: path)
    let ext = url.pathExtension.lowercased()
    var text = ""
    autoreleasepool {
        if ext == "pdf" { text = pdfText(url) }
        else if imageExts.contains(ext) { text = ocrText(url) }
    }
    if text.count > maxChars { text = String(text.prefix(maxChars)) }
    if let data = try? enc.encode(["path": path, "text": text]), let s = String(data: data, encoding: .utf8) {
        print(s)
        fflush(stdout)
    }
}
