// Person matte, on device. Reads raw BGRA frames on stdin, writes one 8-bit mask per frame on stdout.
// usage: matte WIDTH HEIGHT [accurate|balanced|fast]
import Foundation
import Vision
import CoreVideo
setvbuf(stdout, nil, _IOFBF, 1 << 20)
let a = CommandLine.arguments
guard a.count >= 3, let w = Int(a[1]), let h = Int(a[2]) else { fputs("usage: matte W H [quality]\n", stderr); exit(2) }
let request = VNGeneratePersonSegmentationRequest()
let q = a.count > 3 ? a[3] : "accurate"
request.qualityLevel = q == "fast" ? .fast : q == "balanced" ? .balanced : .accurate
request.outputPixelFormat = kCVPixelFormatType_OneComponent8
let handler = VNSequenceRequestHandler()
var buf: CVPixelBuffer?
CVPixelBufferCreate(nil, w, h, kCVPixelFormatType_32BGRA, [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &buf)
let pb = buf!
let finder = VNDetectHumanRectanglesRequest(); finder.upperBodyOnly = false
let whole = CGRect(x: 0, y: 0, width: 1, height: 1)
var roi = whole, count = 0
// A small, distant person is lost when the whole frame is segmented, so look only around them.
func aim() {
  try? handler.perform([finder], on: pb)
  let found = (finder.results ?? []).filter { $0.confidence > 0.4 }.map { $0.boundingBox }
  guard let first = found.first else { if count % 30 == 0 { roi = whole }; return }
  let b = found.dropFirst().reduce(first) { $0.union($1) }
  if roi != whole && roi.insetBy(dx: roi.width * 0.06, dy: roi.height * 0.06).contains(b) && b.height > roi.height * 0.35 { return }
  let px = max(b.width * 0.55, 0.06), py = max(b.height * 0.25, 0.04)
  roi = b.insetBy(dx: -px, dy: -py).intersection(whole)
}
var row = [UInt8](repeating: 0, count: w)
while true {
  let ok: Bool = autoreleasepool {
    CVPixelBufferLockBaseAddress(pb, [])
    let base = CVPixelBufferGetBaseAddress(pb)!, stride = CVPixelBufferGetBytesPerRow(pb)
    var got = true
    for y in 0..<h where got { got = fread(base + y * stride, 1, w * 4, stdin) == w * 4 }
    CVPixelBufferUnlockBaseAddress(pb, [])
    if !got { return false }
    if count % 4 == 0 { aim() }
    count += 1
    request.regionOfInterest = roi
    try? handler.perform([request], on: pb)
    guard let m = request.results?.first?.pixelBuffer else {
      for i in 0..<w { row[i] = 0 }
      for _ in 0..<h { fwrite(row, 1, w, stdout) }
      fflush(stdout); return true
    }
    CVPixelBufferLockBaseAddress(m, .readOnly)
    let mw = CVPixelBufferGetWidth(m), mh = CVPixelBufferGetHeight(m), ms = CVPixelBufferGetBytesPerRow(m)
    let p = CVPixelBufferGetBaseAddress(m)!.assumingMemoryBound(to: UInt8.self)
    let rx = Float(roi.minX) * Float(w), rw = Float(roi.width) * Float(w), ry = Float(1 - roi.maxY) * Float(h), rh = Float(roi.height) * Float(h)
    for y in 0..<h {   // bilinear resize of the looked-at region back to the frame
      let v = (Float(y) + 0.5 - ry) / rh
      if v < 0 || v > 1 { for x in 0..<w { row[x] = 0 }; fwrite(row, 1, w, stdout); continue }
      let fy = max(0, min(Float(mh - 1), v * Float(mh) - 0.5)), y0 = Int(fy), y1 = min(mh - 1, y0 + 1), wy = fy - Float(y0)
      for x in 0..<w {
        let u = (Float(x) + 0.5 - rx) / rw
        if u < 0 || u > 1 { row[x] = 0; continue }
        let fx = max(0, min(Float(mw - 1), u * Float(mw) - 0.5)), x0 = Int(fx), x1 = min(mw - 1, x0 + 1), wx = fx - Float(x0)
        let t = Float(p[y0 * ms + x0]) * (1 - wx) + Float(p[y0 * ms + x1]) * wx
        let b = Float(p[y1 * ms + x0]) * (1 - wx) + Float(p[y1 * ms + x1]) * wx
        row[x] = UInt8(t * (1 - wy) + b * wy)
      }
      fwrite(row, 1, w, stdout)
    }
    CVPixelBufferUnlockBaseAddress(m, .readOnly)
    fflush(stdout); return true
  }
  if !ok { break }
}
