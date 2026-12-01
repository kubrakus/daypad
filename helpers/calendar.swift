// calendar [gun_sayisi] — bugunden itibaren N gunun etkinliklerini JSON olarak yazar (salt okunur).
// Toplanti linki (Meet/Zoom/Teams) konum, not ve URL alanlarindan cikarilir.
import EventKit
import Foundation

let args = CommandLine.arguments
let days = args.count > 1 ? (Int(args[1]) ?? 2) : 2
let outPath: String? = args.firstIndex(of: "--out").flatMap { $0 + 1 < args.count ? args[$0 + 1] : nil }
let store = EKEventStore()
let sem = DispatchSemaphore(value: 0)
var granted = false
if #available(macOS 14.0, *) {
    store.requestFullAccessToEvents { ok, _ in granted = ok; sem.signal() }
} else {
    store.requestAccess(to: .event) { ok, _ in granted = ok; sem.signal() }
}
_ = sem.wait(timeout: .now() + 60)

func out(_ obj: Any) {
    let d = try! JSONSerialization.data(withJSONObject: obj, options: [])
    if let p = outPath { try? d.write(to: URL(fileURLWithPath: p + ".tmp")); try? FileManager.default.moveItem(atPath: p + ".tmp", toPath: p) }
    else { FileHandle.standardOutput.write(d) }
}
guard granted else { out(["error": "takvim izni yok", "events": []]); exit(0) }

let cal = Calendar.current
let start = cal.startOfDay(for: Date())
let end = cal.date(byAdding: .day, value: days, to: start)!
let pred = store.predicateForEvents(withStart: start, end: end, calendars: nil)
let rx = try! NSRegularExpression(pattern: "https?://(meet\\.google\\.com/[a-z0-9-]+|[a-z0-9.-]*zoom\\.us/j/[0-9a-zA-Z?=&._-]+|teams\\.microsoft\\.com/l/meetup-join/[^\\s\"<>]+)", options: [.caseInsensitive])
func meetLink(_ s: String?) -> String? {
    guard let s = s else { return nil }
    let r = NSRange(s.startIndex..., in: s)
    if let m = rx.firstMatch(in: s, range: r), let rr = Range(m.range, in: s) { return String(s[rr]) }
    return nil
}
let iso = ISO8601DateFormatter()
var evs: [[String: Any]] = []
for e in store.events(matching: pred) {
    var myStatus = "none"
    if let att = e.attendees, let me = att.first(where: { $0.isCurrentUser }) {
        switch me.participantStatus {
        case .accepted: myStatus = "accepted"
        case .declined: myStatus = "declined"
        case .tentative: myStatus = "tentative"
        case .pending: myStatus = "pending"
        default: myStatus = "none"
        }
    }
    let link = meetLink(e.url?.absoluteString) ?? meetLink(e.location) ?? meetLink(e.notes)
    var c: [String: Any] = [
        "id": e.eventIdentifier ?? UUID().uuidString,
        "title": e.title ?? "(başlıksız)",
        "start": iso.string(from: e.startDate),
        "end": iso.string(from: e.endDate),
        "allDay": e.isAllDay,
        "calendar": e.calendar.title,
        "color": e.calendar.cgColor.map { col -> String in
            let comps = col.components ?? [0, 0, 0]
            let rgb = comps.count >= 3 ? comps : [comps[0], comps[0], comps[0]]
            return String(format: "#%02x%02x%02x", Int(rgb[0] * 255), Int(rgb[1] * 255), Int(rgb[2] * 255))
        } ?? "#3b6cf6",
        "location": e.location ?? "",
        "attendees": e.attendees?.count ?? 0,
        "status": myStatus,
    ]
    if let l = link { c["meet"] = l }
    if let o = e.organizer?.name { c["organizer"] = o }
    evs.append(c)
}
evs.sort { ($0["start"] as! String) < ($1["start"] as! String) }
out(["events": evs, "calendars": store.calendars(for: .event).map { $0.title }])
