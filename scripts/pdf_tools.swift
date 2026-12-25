import Foundation
import PDFKit
import AppKit
import WebKit

let args = CommandLine.arguments
guard args.count >= 2 else {
    fputs("""
    Usage:
      pdf_tools inspect <pdf> <out.json>
      pdf_tools extract-text <pdf> <out_dir>
      pdf_tools page-map <pdf> <markers.json> <out.json>
      pdf_tools verify <pdf> <out.json> [search_term]
      pdf_tools render-preview <pdf> <out_dir> <p1,p2,...> [long_edge_px]
      pdf_tools webkit-pdf <html_path> <pdf_path> <landscape|portrait>
    \n
    """, stderr)
    exit(1)
}

let cmd = args[1]

func writeJSON(_ obj: Any, to path: String) {
    let data = try! JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys])
    let url = URL(fileURLWithPath: path)
    try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try! data.write(to: url)
}

func cleanWS(_ s: String) -> String {
    return s.replacingOccurrences(of: "\\s+", with: "", options: .regularExpression)
}

func dumpOutline(_ node: PDFOutline, doc: PDFDocument, depth: Int, into arr: inout [[String: Any]]) {
    let label = (node.label ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    let pageIdx = node.destination?.page.map { doc.index(for: $0) + 1 } ?? -1
    if !label.isEmpty && pageIdx > 0 {
        arr.append(["label": label, "page": pageIdx, "depth": depth])
    }
    for i in 0..<node.numberOfChildren {
        if let child = node.child(at: i) {
            dumpOutline(child, doc: doc, depth: depth + 1, into: &arr)
        }
    }
}

switch cmd {
case "inspect":
    guard args.count >= 4 else { fputs("inspect <pdf> <out.json>\n", stderr); exit(1) }
    let pdfPath = args[2], outPath = args[3]
    guard let doc = PDFDocument(url: URL(fileURLWithPath: pdfPath)) else {
        fputs("Cannot open PDF: \(pdfPath)\n", stderr); exit(1)
    }
    var outline: [[String: Any]] = []
    if let root = doc.outlineRoot { dumpOutline(root, doc: doc, depth: 0, into: &outline) }

    // Sample up to 15 spread pages to decide text-layer vs scanned
    let total = doc.pageCount
    let step = max(1, total / 15)
    var sampleChars = 0
    var sampleCount = 0
    for i in stride(from: 0, to: total, by: step) {
        let txt = doc.page(at: i)?.string ?? ""
        sampleChars += txt.trimmingCharacters(in: .whitespacesAndNewlines).count
        sampleCount += 1
    }
    let avgChars = sampleCount > 0 ? Double(sampleChars) / Double(sampleCount) : 0.0
    let isScanned = avgChars < 80.0
    let out: [String: Any] = [
        "pdf_path": pdfPath,
        "page_count": total,
        "outline_count": outline.count,
        "outline": outline,
        "sample_pages_checked": sampleCount,
        "avg_chars_per_sample_page": (avgChars * 10.0).rounded() / 10.0,
        "is_scanned": isScanned
    ]
    writeJSON(out, to: outPath)
    print("Inspected \(total) pages (outline=\(outline.count), avgChars=\(String(format: "%.1f", avgChars)), scanned=\(isScanned)) -> \(outPath)")

case "extract-text":
    guard args.count >= 4 else { fputs("extract-text <pdf> <out_dir>\n", stderr); exit(1) }
    let pdfPath = args[2], outDir = args[3]
    guard let doc = PDFDocument(url: URL(fileURLWithPath: pdfPath)) else {
        fputs("Cannot open PDF: \(pdfPath)\n", stderr); exit(1)
    }
    let fm = FileManager.default
    try? fm.createDirectory(atPath: outDir, withIntermediateDirectories: true)
    for i in 0..<doc.pageCount {
        let txt = doc.page(at: i)?.string ?? ""
        let outFile = String(format: "%@/page_%03d.txt", outDir, i + 1)
        try! txt.write(toFile: outFile, atomically: true, encoding: .utf8)
    }
    print("Extracted text for \(doc.pageCount) pages -> \(outDir)")

case "page-map":
    guard args.count >= 5 else { fputs("page-map <pdf> <markers.json> <out.json>\n", stderr); exit(1) }
    let pdfPath = args[2], markersPath = args[3], outPath = args[4]
    guard let doc = PDFDocument(url: URL(fileURLWithPath: pdfPath)),
          let mData = try? Data(contentsOf: URL(fileURLWithPath: markersPath)),
          let markers = (try? JSONSerialization.jsonObject(with: mData)) as? [[String: Any]] else {
        fputs("Failed to read PDF or markers JSON\n", stderr); exit(1)
    }
    var pageTexts: [String] = []
    pageTexts.reserveCapacity(doc.pageCount)
    for i in 0..<doc.pageCount {
        pageTexts.append(cleanWS(doc.page(at: i)?.string ?? ""))
    }

    var result: [String: Int] = [:]
    for m in markers {
        guard let key = m["key"] as? String,
              let patRaw = m["pattern"] as? String else { continue }
        let pat = cleanWS(patRaw)
        var startZero = 1
        if let startPg = m["start_page"] as? Int {
            startZero = max(0, startPg - 1)
        } else if let afterKey = m["after"] as? String {
            if afterKey == "start" {
                startZero = 1
            } else if let prevPg = result[afterKey], prevPg > 0 {
                startZero = prevPg - 1
            }
        }
        var found = -1
        if startZero < doc.pageCount {
            for i in startZero..<doc.pageCount {
                if pageTexts[i].contains(pat) {
                    found = i + 1
                    break
                }
            }
        }
        if found == -1 {
            // Fallback search from page 2
            for i in min(1, max(0, doc.pageCount - 1))..<doc.pageCount {
                if pageTexts[i].contains(pat) { found = i + 1; break }
            }
        }
        result[key] = found
    }
    writeJSON(result, to: outPath)
    let missing = result.filter { $0.value <= 0 }.map { $0.key }.sorted()
    print("Mapped \(result.count) markers across \(doc.pageCount) pages (missing=\(missing.count): \(missing)) -> \(outPath)")

case "verify":
    guard args.count >= 4 else { fputs("verify <pdf> <out.json> [search_term]\n", stderr); exit(1) }
    let pdfPath = args[2], outPath = args[3]
    let searchTerm = args.count >= 5 ? args[4] : ""
    guard let doc = PDFDocument(url: URL(fileURLWithPath: pdfPath)) else {
        fputs("Cannot open PDF: \(pdfPath)\n", stderr); exit(1)
    }
    let count = doc.pageCount
    var widthPt = 0.0, heightPt = 0.0
    if let p0 = doc.page(at: 0) {
        let mb = p0.bounds(for: .mediaBox)
        widthPt = Double(mb.width)
        heightPt = Double(mb.height)
    }
    let orientation = widthPt > heightPt ? "landscape" : "portrait"
    let fileSize = (try? FileManager.default.attributesOfItem(atPath: pdfPath)[.size] as? Int) ?? 0
    var hits = -1
    if !searchTerm.isEmpty {
        hits = doc.findString(searchTerm, withOptions: []).count
    }
    let out: [String: Any] = [
        "pdf_path": pdfPath,
        "page_count": count,
        "width_pt": Int(widthPt.rounded()),
        "height_pt": Int(heightPt.rounded()),
        "orientation": orientation,
        "file_size_bytes": fileSize,
        "search_term": searchTerm,
        "search_hits": hits
    ]
    writeJSON(out, to: outPath)
    print("Verified PDF: \(count) pages, \(Int(widthPt))x\(Int(heightPt))pt (\(orientation)), \(fileSize) bytes, search(\(searchTerm))=\(hits)")

case "render-preview":
    guard args.count >= 5 else { fputs("render-preview <pdf> <out_dir> <p1,p2,...> [long_edge_px]\n", stderr); exit(1) }
    let pdfPath = args[2], outDir = args[3], listStr = args[4]
    let longEdge: CGFloat = args.count >= 6 ? CGFloat(Double(args[5]) ?? 1684.0) : 1684.0
    guard let doc = PDFDocument(url: URL(fileURLWithPath: pdfPath)) else {
        fputs("Cannot open PDF: \(pdfPath)\n", stderr); exit(1)
    }
    try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
    let pages = listStr.split(separator: ",").compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
    var rendered = 0
    for p in pages where p >= 1 && p <= doc.pageCount {
        guard let page = doc.page(at: p - 1) else { continue }
        let mb = page.bounds(for: .mediaBox)
        let ratio = mb.width > 0 && mb.height > 0 ? mb.width / mb.height : 1.414
        let size = mb.width >= mb.height
            ? NSSize(width: longEdge, height: longEdge / ratio)
            : NSSize(width: longEdge * ratio, height: longEdge)
        let thumb = page.thumbnail(of: size, for: .mediaBox)
        guard let tiff = thumb.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { continue }
        let outFP = "\(outDir)/preview_p\(p).png"
        try? png.write(to: URL(fileURLWithPath: outFP))
        rendered += 1
    }
    print("Rendered \(rendered) preview PNGs -> \(outDir)")

case "webkit-pdf":
    guard args.count >= 5 else { fputs("webkit-pdf <html_path> <pdf_path> <landscape|portrait>\n", stderr); exit(1) }
    let htmlPath = args[2], pdfPath = args[3], orient = args[4].lowercased()
    let isLandscape = (orient == "landscape")
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)

    class PDFExporter: NSObject, WKNavigationDelegate {
        let outPath: String
        let isLandscape: Bool
        var wv: WKWebView!
        init(outPath: String, isLandscape: Bool) {
            self.outPath = outPath
            self.isLandscape = isLandscape
        }
        func start(htmlURL: URL) {
            let cfg = WKWebViewConfiguration()
            let frame = isLandscape ? NSRect(x: 0, y: 0, width: 1122, height: 794) : NSRect(x: 0, y: 0, width: 794, height: 1122)
            wv = WKWebView(frame: frame, configuration: cfg)
            wv.navigationDelegate = self
            wv.loadFileURL(htmlURL, allowingReadAccessTo: htmlURL.deletingLastPathComponent())
        }
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            // Use NSPrintOperation for true paginated A4 PDF export
            let printInfo = NSPrintInfo.shared.copy() as! NSPrintInfo
            printInfo.paperSize = isLandscape ? NSSize(width: 841.89, height: 595.28) : NSSize(width: 595.28, height: 841.89)
            printInfo.orientation = isLandscape ? .landscape : .portrait
            printInfo.topMargin = 18
            printInfo.bottomMargin = 18
            printInfo.leftMargin = 18
            printInfo.rightMargin = 18
            printInfo.horizontalPagination = .fit
            printInfo.verticalPagination = .automatic
            printInfo.jobDisposition = .save
            printInfo.dictionary()[NSPrintInfo.AttributeKey.jobSavingURL] = URL(fileURLWithPath: outPath)

            let op = webView.printOperation(with: printInfo)
            op.showsPrintPanel = false
            op.showsProgressPanel = false
            let ok = op.run()
            if ok {
                print("WebKit exported PDF -> \(outPath)")
                exit(0)
            } else {
                fputs("WebKit printOperation failed\n", stderr)
                exit(1)
            }
        }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            fputs("WebKit navigation failed: \(error)\n", stderr)
            exit(1)
        }
    }

    let exporter = PDFExporter(outPath: pdfPath, isLandscape: isLandscape)
    exporter.start(htmlURL: URL(fileURLWithPath: htmlPath))
    DispatchQueue.main.asyncAfter(deadline: .now() + 90) {
        fputs("WebKit PDF export timed out\n", stderr)
        exit(1)
    }
    app.run()

default:
    fputs("Unknown subcommand: \(cmd)\n", stderr)
    exit(1)
}
