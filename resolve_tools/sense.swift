// What a picture shows and what a sound is, worked out on this Mac by Apple's own Vision and SoundAnalysis. Nothing is sent anywhere.
//   sense look    image paths on standard input, one a line; one JSON object a line, in the same order
//   sense hear F  a sound file; one JSON object for each second
//   sense words   every picture label and sound label there is
// Boxes are [x, y, width, height] as shares of the picture, from its top left.
import Foundation
import SoundAnalysis
import Vision

func emit(_ value: Any) {
  let data = try! JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .withoutEscapingSlashes])
  FileHandle.standardOutput.write(data + Data("\n".utf8))
}
func short(_ v: Double) -> Double { (v * 1000).rounded() / 1000 }
func box(_ b: CGRect) -> [Double] { [b.minX, 1 - b.maxY, b.width, b.height].map { short(Double($0)) } }

func look(_ path: String) -> [String: Any] {
  let classify = VNClassifyImageRequest(), faces = VNDetectFaceRectanglesRequest(), people = VNDetectHumanRectanglesRequest()
  let read = VNRecognizeTextRequest(), notice = VNGenerateAttentionBasedSaliencyImageRequest()
  people.upperBodyOnly = false
  read.recognitionLevel = .accurate
  read.usesLanguageCorrection = false
  read.automaticallyDetectsLanguage = true
  read.minimumTextHeight = 0.02
  var requests: [VNRequest] = [classify, faces, people, read, notice]
  if #available(macOS 15.0, *) { requests.append(VNCalculateImageAestheticsScoresRequest()) }
  let handler = VNImageRequestHandler(url: URL(fileURLWithPath: path))
  do { try handler.perform(requests) } catch { return ["error": "\(error.localizedDescription)"] }
  var out: [String: Any] = [:], labels: [String: Double] = [:]
  for r in classify.results ?? [] where r.confidence >= 0.2 { labels[r.identifier] = short(Double(r.confidence)) }
  out["labels"] = labels
  // A bus at the side of a wide view is lost when the whole picture is judged at once, so each third is judged as well.
  var parts: [String: Double] = [:]
  for at in [0.0, 0.3, 0.6] {
    let near = VNClassifyImageRequest()
    near.regionOfInterest = CGRect(x: at, y: 0, width: 0.4, height: 1)
    try? handler.perform([near])
    for r in near.results ?? [] where r.confidence >= 0.3 && labels[r.identifier] == nil {
      parts[r.identifier] = max(parts[r.identifier] ?? 0, short(Double(r.confidence)))
    }
  }
  out["parts"] = parts
  out["faces"] = (faces.results ?? []).filter { $0.confidence > 0.5 }.map { box($0.boundingBox) }
  out["people"] = (people.results ?? []).filter { $0.confidence > 0.5 }.map { box($0.boundingBox) }
  out["text"] = (read.results ?? []).compactMap { r -> [String: Any]? in
    guard let t = r.topCandidates(1).first, t.confidence >= 0.5 else { return nil }
    return ["text": t.string, "box": box(r.boundingBox)]
  }
  if let s = notice.results?.first?.salientObjects?.first { out["notice"] = box(s.boundingBox) }
  if #available(macOS 15.0, *), let a = requests.last?.results?.first as? VNImageAestheticsScoresObservation { out["beauty"] = short(Double(a.overallScore)) }
  return out
}

final class Ear: NSObject, SNResultsObserving {
  func request(_ request: SNRequest, didProduce result: SNResult) {
    guard let r = result as? SNClassificationResult else { return }
    var sounds: [String: Double] = [:]
    for c in r.classifications where c.confidence >= 0.2 { sounds[c.identifier] = short(c.confidence) }
    emit(["at": short(r.timeRange.start.seconds), "sounds": sounds])
  }
  func request(_ request: SNRequest, didFailWithError error: Error) { fputs("\(error.localizedDescription)\n", stderr); exit(1) }
}

let a = CommandLine.arguments
switch a.count > 1 ? a[1] : "" {
case "look":
  var paths: [String] = []
  while let line = readLine() { paths.append(line) }
  var found = [[String: Any]](repeating: [:], count: paths.count)
  let lock = NSLock(), gate = DispatchSemaphore(value: 4)
  DispatchQueue.concurrentPerform(iterations: paths.count) { i in
    gate.wait()
    let seen = autoreleasepool { look(paths[i]) }
    lock.lock(); found[i] = seen; lock.unlock()
    gate.signal()
  }
  found.forEach(emit)
case "hear" where a.count > 2:
  let request = try SNClassifySoundRequest(classifierIdentifier: .version1)
  request.windowDuration = CMTime(seconds: 1, preferredTimescale: 48000)
  request.overlapFactor = 0
  let analyzer = try SNAudioFileAnalyzer(url: URL(fileURLWithPath: a[2])), ear = Ear()
  try analyzer.add(request, withObserver: ear)
  analyzer.analyze()
case "words":
  emit(["look": try VNClassifyImageRequest().supportedIdentifiers(), "hear": try SNClassifySoundRequest(classifierIdentifier: .version1).knownClassifications])
default:
  fputs("usage: sense look | hear FILE | words\n", stderr); exit(2)
}
