import Foundation

let args = CommandLine.arguments
guard args.count >= 3 else {
    fputs("Usage: pinyin_sort <input.json> <output.json>\n", stderr)
    exit(1)
}

func toPinyinKey(_ s: String) -> (pinyin: String, letter: String) {
    // Strip leading star markers when computing sort key so ★ entries sit alphabetically
    var trimmed = s.trimmingCharacters(in: .whitespacesAndNewlines)
    while trimmed.hasPrefix("★") || trimmed.hasPrefix("☆") {
        trimmed.removeFirst()
        trimmed = trimmed.trimmingCharacters(in: .whitespaces)
    }
    if trimmed.isEmpty { return ("zzz", "#") }
    let mutable = NSMutableString(string: trimmed) as CFMutableString
    CFStringTransform(mutable, nil, kCFStringTransformToLatin, false)
    CFStringTransform(mutable, nil, kCFStringTransformStripDiacritics, false)
    let raw = (mutable as String).lowercased()
    let filtered = raw.unicodeScalars.filter {
        ($0.value >= 97 && $0.value <= 122) || ($0.value >= 48 && $0.value <= 57) || $0 == " "
    }
    let clean = String(String.UnicodeScalarView(filtered)).trimmingCharacters(in: .whitespaces)
    if let first = clean.first, first.isLetter {
        return (clean, String(first).uppercased())
    }
    return ("z_" + clean, "#")
}

let inURL = URL(fileURLWithPath: args[1])
let outURL = URL(fileURLWithPath: args[2])

guard let data = try? Data(contentsOf: inURL),
      var arr = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] else {
    fputs("Failed to read JSON array from \(args[1])\n", stderr)
    exit(1)
}

for i in 0..<arr.count {
    let term = (arr[i]["term"] as? String) ?? ""
    let (py, letter) = toPinyinKey(term)
    arr[i]["pinyin"] = py
    arr[i]["letter"] = letter
}

arr.sort { a, b in
    let la = (a["letter"] as? String) ?? "#"
    let lb = (b["letter"] as? String) ?? "#"
    if la != lb { return la < lb }
    let pa = (a["pinyin"] as? String) ?? ""
    let pb = (b["pinyin"] as? String) ?? ""
    if pa != pb { return pa < pb }
    let ta = (a["term"] as? String) ?? ""
    let tb = (b["term"] as? String) ?? ""
    return ta < tb
}

let outData = try JSONSerialization.data(withJSONObject: arr, options: [.prettyPrinted, .sortedKeys])
try outData.write(to: outURL)
print("Sorted \(arr.count) index entries with Pinyin keys -> \(args[2])")
