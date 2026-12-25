import Foundation
import PDFKit
import Vision
import CoreGraphics

let args = CommandLine.arguments
guard args.count >= 3 else {
    fputs("Usage: ocr_pdf <pdfPath> <outDir> [startPage] [endPage] [scale] [concurrency]\n", stderr)
    exit(1)
}

let pdfPath = args[1]
let outDir = args[2]
let startArg = args.count >= 4 ? (Int(args[3]) ?? 1) : 1
let endArg = args.count >= 5 ? (Int(args[4]) ?? 99999) : 99999
let scale: CGFloat = args.count >= 6 ? CGFloat(Double(args[5]) ?? 2.0) : 2.0
let concurrency = args.count >= 7 ? (Int(args[6]) ?? 4) : 4

let pdfURL = URL(fileURLWithPath: pdfPath)
guard let doc = PDFDocument(url: pdfURL) else {
    fputs("Failed to open PDF at \(pdfPath)\n", stderr)
    exit(1)
}

let totalPages = doc.pageCount
let startPage = max(1, startArg)
let endPage = min(totalPages, endArg)
let fm = FileManager.default
try? fm.createDirectory(atPath: outDir, withIntermediateDirectories: true)

struct LineItem {
    let text: String
    let minX: CGFloat
    let midY: CGFloat
}

func sortAndJoin(_ observations: [VNRecognizedTextObservation]) -> String {
    var items: [LineItem] = []
    items.reserveCapacity(observations.count)
    for obs in observations {
        guard let top = obs.topCandidates(1).first else { continue }
        let s = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty { continue }
        let box = obs.boundingBox
        items.append(LineItem(text: s, minX: box.minX, midY: box.midY))
    }
    if items.isEmpty { return "" }
    items.sort { a, b in
        if abs(a.midY - b.midY) > 0.008 {
            return a.midY > b.midY
        }
        return a.minX < b.minX
    }
    var rows: [[LineItem]] = []
    var rowAnchorY: [CGFloat] = []
    for item in items {
        if let lastY = rowAnchorY.last, abs(item.midY - lastY) <= 0.012 {
            rows[rows.count - 1].append(item)
            let count = CGFloat(rows[rows.count - 1].count)
            rowAnchorY[rowAnchorY.count - 1] = ((count - 1) * lastY + item.midY) / count
        } else {
            rows.append([item])
            rowAnchorY.append(item.midY)
        }
    }
    var lines: [String] = []
    lines.reserveCapacity(rows.count)
    for var row in rows {
        row.sort { $0.minX < $1.minX }
        lines.append(row.map { $0.text }.joined(separator: "  "))
    }
    return lines.joined(separator: "\n")
}

func renderPageToCGImage(_ page: PDFPage, scale: CGFloat) -> CGImage? {
    let mediaBox = page.bounds(for: .mediaBox)
    var width = max(2, Int(ceil(mediaBox.width * scale)))
    var height = max(2, Int(ceil(mediaBox.height * scale)))
    if width % 2 != 0 { width += 1 }
    if height % 2 != 0 { height += 1 }
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    let bitmapInfo = CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue
    guard let ctx = CGContext(
        data: nil,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: width * 4,
        space: colorSpace,
        bitmapInfo: bitmapInfo
    ) else { return nil }
    ctx.setFillColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 1.0)
    ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
    ctx.saveGState()
    ctx.scaleBy(x: scale, y: scale)
    ctx.translateBy(x: -mediaBox.origin.x, y: -mediaBox.origin.y)
    page.draw(with: .mediaBox, to: ctx)
    ctx.restoreGState()
    return ctx.makeImage()
}

let count = max(0, endPage - startPage + 1)
print("OCR starting: pages \(startPage)...\(endPage) (total \(count)), scale=\(scale), concurrency=\(concurrency)")
fflush(stdout)

let startTime = Date()
let sema = DispatchSemaphore(value: max(1, concurrency))
let progressLock = NSLock()
var doneCount = 0
var failCount = 0
var skippedCount = 0
let renderQueue = DispatchQueue(label: "pdf.render")

DispatchQueue.concurrentPerform(iterations: count) { i in
    sema.wait()
    defer { sema.signal() }
    let pageNum = startPage + i
    let outPath = String(format: "%@/page_%03d.txt", outDir, pageNum)
    if fm.fileExists(atPath: outPath) {
        progressLock.lock()
        doneCount += 1
        skippedCount += 1
        progressLock.unlock()
        return
    }
    var success = false
    autoreleasepool {
        var cgImg: CGImage?
        renderQueue.sync {
            if let page = doc.page(at: pageNum - 1) {
                cgImg = renderPageToCGImage(page, scale: scale)
            }
        }
        guard let image = cgImg else {
            fputs("Failed to render page \(pageNum)\n", stderr)
            return
        }
        let req = VNRecognizeTextRequest()
        req.recognitionLevel = .accurate
        req.recognitionLanguages = ["zh-Hans", "en-US"]
        req.usesLanguageCorrection = true

        let handler = VNImageRequestHandler(cgImage: image, options: [:])
        do {
            try handler.perform([req])
            let text = sortAndJoin(req.results ?? [])
            try text.write(toFile: outPath, atomically: true, encoding: .utf8)
            success = true
        } catch {
            fputs("OCR error page \(pageNum): \(error)\n", stderr)
        }
    }
    progressLock.lock()
    doneCount += 1
    if !success { failCount += 1 }
    if doneCount % 25 == 0 || doneCount == count {
        let elapsed = Date().timeIntervalSince(startTime)
        print(String(format: "Progress: %d/%d (skipped: %d, failed: %d) in %.1fs", doneCount, count, skippedCount, failCount, elapsed))
        fflush(stdout)
    }
    progressLock.unlock()
}

let totalElapsed = Date().timeIntervalSince(startTime)
print(String(format: "OCR COMPLETE: %d pages (%d skipped, %d failed), %.1fs total", doneCount, skippedCount, failCount, totalElapsed))
if failCount > 0 { exit(1) }
