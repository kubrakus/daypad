// Daypad.app — yerel pencere (WKWebView) + Dock ikonu + genel kısayol (varsayılan ⌥Space).
// Sunucu kapalıysa başlatır; harici bağlantıları varsayılan tarayıcıda açar. "--background" ile gizli başlar.
import AppKit
import Carbon.HIToolbox
import WebKit
import UserNotifications

let bundle = Bundle.main
// DMG paketi: Python ve kod uygulamanin icinde (Contents/Resources/server). Yoksa ~/.daypad kurulumu (install.sh).
let bundledServer = (bundle.resourcePath ?? "") + "/server/daypad-server"
let isBundled = FileManager.default.isExecutableFile(atPath: bundledServer)
let appDir = (bundle.object(forInfoDictionaryKey: "DaypadAppDir") as? String) ?? (bundle.object(forInfoDictionaryKey: "DuzenAppDir") as? String) ?? (NSHomeDirectory() + "/.daypad")
let serverPattern = isBundled ? bundledServer : appDir + "/server.py"  // yeniden baslatmada kapatilacak surec
let dataDir: String = {
    let asd = NSHomeDirectory() + "/Library/Application Support/"
    let fm = FileManager.default
    return (fm.fileExists(atPath: asd + "Duzen") && !fm.fileExists(atPath: asd + "Daypad")) ? asd + "Duzen" : asd + "Daypad"
}()
let port = ProcessInfo.processInfo.environment["DUZEN_PORT"] ?? "47821"
let startHidden = CommandLine.arguments.contains("--background")

func token() -> String {
    (try? String(contentsOfFile: dataDir + "/token", encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
}

func ping() -> Bool {
    guard let u = URL(string: "http://127.0.0.1:\(port)/api/ping") else { return false }
    var req = URLRequest(url: u, timeoutInterval: 1)
    req.setValue(token(), forHTTPHeaderField: "X-Duzen-Token")
    let sem = DispatchSemaphore(value: 0)
    var ok = false
    URLSession.shared.dataTask(with: req) { _, r, _ in ok = (r as? HTTPURLResponse)?.statusCode == 200; sem.signal() }.resume()
    _ = sem.wait(timeout: .now() + 1.5)
    return ok
}

func ensureServer() -> Bool {  // sunucu: <appDir>/duzen.py (motor dosya adi degismedi)
    if ping() { return true }
    if isBundled { return startBundledServer() }
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    p.arguments = ["python3", appDir + "/duzen.py", "ui", "--no-open"]
    p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    p.environment = env
    try? p.run()
    p.waitUntilExit()
    for _ in 0..<40 { if ping() { return true }; Thread.sleep(forTimeInterval: 0.15) }
    return false
}

// gomulu sunucu: arka planda calismaya devam eder (pencere kapansa da), ciktisi server.log'a yazilir
func startBundledServer() -> Bool {
    let fm = FileManager.default
    try? fm.createDirectory(atPath: dataDir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    let logPath = dataDir + "/server.log"
    if !fm.fileExists(atPath: logPath) { fm.createFile(atPath: logPath, contents: nil, attributes: [.posixPermissions: 0o600]) }
    let log = FileHandle(forWritingAtPath: logPath)
    log?.seekToEndOfFile()
    let p = Process()
    p.executableURL = URL(fileURLWithPath: bundledServer)
    p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory())
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    p.environment = env
    p.standardInput = FileHandle.nullDevice
    p.standardOutput = log ?? FileHandle.nullDevice
    p.standardError = log ?? FileHandle.nullDevice
    do { try p.run() } catch { return false }
    // ilk acilista paket dosyalari diskten okunur; 15 sn'ye kadar bekle
    for _ in 0..<100 { if ping() { return true }; if !p.isRunning { return ping() }; Thread.sleep(forTimeInterval: 0.15) }
    return false
}

// Notu A4 PDF olarak kaydeder: gorunmeyen bir pencerede WKWebView + NSPrintOperation (sayfalara boler).
final class PDFExporter: NSObject, WKNavigationDelegate {
    static var active: [PDFExporter] = []
    let win: NSWindow, web: WKWebView, out: URL, done: (Bool, String) -> Void
    init(html: String, out: URL, done: @escaping (Bool, String) -> Void) {
        win = NSWindow(contentRect: NSRect(x: -10000, y: -10000, width: 595, height: 842), styleMask: [.borderless], backing: .buffered, defer: false)
        web = WKWebView(frame: NSRect(x: 0, y: 0, width: 595, height: 842))
        self.out = out; self.done = done
        super.init()
        win.contentView = web
        win.orderBack(nil)
        web.navigationDelegate = self
        PDFExporter.active.append(self)
        web.loadHTMLString(html, baseURL: nil)
    }
    func webView(_ w: WKWebView, didFinish n: WKNavigation!) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.print() }
    }
    func print() {
        let pi = NSPrintInfo(dictionary: [.jobSavingURL: out])
        pi.jobDisposition = .save
        pi.paperSize = NSSize(width: 595, height: 842)
        pi.topMargin = 40; pi.bottomMargin = 40; pi.leftMargin = 40; pi.rightMargin = 40
        pi.horizontalPagination = .fit; pi.verticalPagination = .automatic
        pi.isHorizontallyCentered = false; pi.isVerticallyCentered = false
        let op = web.printOperation(with: pi)
        op.showsPrintPanel = false; op.showsProgressPanel = false
        op.view?.frame = web.bounds
        op.runModal(for: win, delegate: self, didRun: #selector(printed(_:success:contextInfo:)), contextInfo: nil)
    }
    @objc func printed(_ op: NSPrintOperation, success: Bool, contextInfo: UnsafeMutableRawPointer?) {
        let ok = success && FileManager.default.fileExists(atPath: out.path)
        done(ok, out.path)
        win.orderOut(nil)
        PDFExporter.active.removeAll { $0 === self }
    }
}

class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate, WKScriptMessageHandler, UNUserNotificationCenterDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var hotKeyRef: EventHotKeyRef?

    func applicationDidFinishLaunching(_ n: Notification) {
        buildMenu()
        let iconPath = dataDir + "/dock-icon.png"   // avatara gore uretilen ikon (son hali)
        if let img = NSImage(contentsOfFile: iconPath) { NSApp.applicationIconImage = img }
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "duzen")
        cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")
        cfg.preferences.javaScriptCanOpenWindowsAutomatically = true
        cfg.websiteDataStore = .default()
        web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsMagnification = true
        web.setValue(false, forKey: "drawsBackground")
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1440, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "Daypad"
        window.titlebarAppearsTransparent = false
        window.contentView = web
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.setFrameAutosaveName("DaypadMain")
        if !window.setFrameUsingName("DaypadMain") { window.center() }
        window.minSize = NSSize(width: 900, height: 600)
        registerHotKey()
        startShareWatch()
        // bildirimler Daypad'in kendisinden gitsin (tiklayinca Daypad acilsin, Script Editor degil)
        let nc = UNUserNotificationCenter.current()
        nc.delegate = self
        nc.requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
        Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.pullNotifications() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) { self.pullNotifications() }
        DispatchQueue.global().async {
            let ok = ensureServer()
            DispatchQueue.main.async {
                if ok { self.load() } else {
                    self.web.loadHTMLString("<body style='font:15px -apple-system;padding:40px'><h2>Daypad sunucusu başlamadı</h2><p>Terminalde <code>duzen ui</code> çalıştırıp günlüğe bak: ~/Library/Application Support/Daypad/server.log</p></body>", baseURL: nil)
                }
            }
        }
        if startHidden { NSApp.hide(nil) } else { show() }
    }

    func load() {
        if let u = URL(string: "http://127.0.0.1:\(port)/?token=\(token())") { web.load(URLRequest(url: u)) }
    }

    func show() {
        if web.url == nil && ping() { load() }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func toggle() {
        if NSApp.isActive && window.isVisible && window.isKeyWindow { NSApp.hide(nil) } else { show() }
    }

    // Dock ikonuna tıklama
    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows f: Bool) -> Bool { show(); return true }
    // pencereyi kapatmak uygulamadan çıkmaz (kısayol çalışmaya devam eder)
    func windowShouldClose(_ s: NSWindow) -> Bool { window.orderOut(nil); return false }
    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { false }

    // yerel olmayan her şey varsayılan tarayıcıda
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, let h = u.host, !(h == "127.0.0.1" || h == "localhost"), u.scheme?.hasPrefix("http") == true || u.scheme == "mailto" || u.scheme == "slack" {
            NSWorkspace.shared.open(u); decisionHandler(.cancel); return
        }
        decisionHandler(.allow)
    }
    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures f: WKWindowFeatures) -> WKWebView? {
        if let u = a.request.url { NSWorkspace.shared.open(u) }
        return nil
    }
    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let op = NSOpenPanel(); op.allowsMultipleSelection = p.allowsMultipleSelection; op.canChooseDirectories = p.allowsDirectories
        op.beginSheetModal(for: window) { r in completionHandler(r == .OK ? op.urls : nil) }
    }
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = m; a.beginSheetModal(for: window) { _ in completionHandler() }
    }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = m; a.addButton(withTitle: "Tamam"); a.addButton(withTitle: "Vazgeç")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn) }
    }
    func webView(_ w: WKWebView, runJavaScriptTextInputPanelWithPrompt p: String, defaultText d: String?, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let a = NSAlert(); a.messageText = p; a.addButton(withTitle: "Tamam"); a.addButton(withTitle: "Vazgeç")
        let tf = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24)); tf.stringValue = d ?? ""; a.accessoryView = tf
        a.window.initialFirstResponder = tf
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn ? tf.stringValue : nil) }
    }
    func webViewWebContentProcessDidTerminate(_ w: WKWebView) { load() }
    func webView(_ w: WKWebView, didFail n: WKNavigation!, withError e: Error) { retry() }
    func webView(_ w: WKWebView, didFailProvisionalNavigation n: WKNavigation!, withError e: Error) { retry() }
    func retry() { DispatchQueue.global().async { if ensureServer() { DispatchQueue.main.async { self.load() } } } }

    func registerHotKey() {
        let d = UserDefaults.standard
        let key = d.object(forKey: "hotKeyCode") as? Int ?? kVK_Space
        let mods = d.object(forKey: "hotKeyMods") as? Int ?? optionKey
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, ud in
            let me = Unmanaged<AppDelegate>.fromOpaque(ud!).takeUnretainedValue()
            DispatchQueue.main.async { me.toggle() }
            return noErr
        }, 1, &spec, Unmanaged.passUnretained(self).toOpaque(), nil)
        let id = EventHotKeyID(signature: OSType(0x445A4E31), id: 1)  // 'DZN1'
        RegisterEventHotKey(UInt32(key), UInt32(mods), id, GetApplicationEventTarget(), 0, &hotKeyRef)
    }

    // JS -> {icon: "data:image/png;base64,..."}: Dock ikonunu avatara gore degistir
    func userContentController(_ uc: WKUserContentController, didReceive m: WKScriptMessage) {
        if let d = m.body as? [String: Any], d["restart"] as? Bool == true { restartServer(); return }
        if let d = m.body as? [String: Any], let html = d["pdf"] as? String { savePDF(html: html, name: d["name"] as? String ?? "Not"); return }
        guard let d = m.body as? [String: Any], let s = d["icon"] as? String, let i = s.range(of: "base64,"),
              let data = Data(base64Encoded: String(s[i.upperBound...])), let img = NSImage(data: data) else { return }
        NSApp.applicationIconImage = img
        let f = dataDir + "/dock-icon.png"
        let old = try? Data(contentsOf: URL(fileURLWithPath: f))
        try? data.write(to: URL(fileURLWithPath: f))
        // uygulama kapaliyken de Dock/Finder ayni ikonu gostersin: paketin "ozel ikonu" (kod imzasina dokunmaz)
        if old != data || !FileManager.default.fileExists(atPath: Bundle.main.bundlePath + "/Icon\r") {
            NSWorkspace.shared.setIcon(img, forFile: Bundle.main.bundlePath, options: [])
        }
    }

    // notu PDF olarak Indirilenler'e kaydeder (ustune yazmaz), Finder'da gosterir, arayuze haber verir
    func savePDF(html: String, name: String) {
        let dl = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first ?? URL(fileURLWithPath: NSHomeDirectory())
        let clean = String(name.map { "/:\\?%*|\"<>".contains($0) ? " " : $0 }).trimmingCharacters(in: .whitespaces)
        let base = String((clean.isEmpty ? "Not" : clean).prefix(80))
        var out = dl.appendingPathComponent(base + ".pdf"), i = 2
        while FileManager.default.fileExists(atPath: out.path) { out = dl.appendingPathComponent("\(base) (\(i)).pdf"); i += 1 }
        _ = PDFExporter(html: html, out: out) { [weak self] ok, path in
            if ok { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]) }
            let js = "window.daypadPdfDone && daypadPdfDone(\(ok ? "true" : "false"), \(String(data: try! JSONSerialization.data(withJSONObject: [path]), encoding: .utf8)!))"
            self?.web.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    // sunucuyu uygulamanin kendisi yeniden baslatir -> macOS izinleri (Spotify, Notlar...) "Daypad" adina sorulur
    func restartServer() {
        DispatchQueue.global().async {
            let k = Process()
            k.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
            k.arguments = ["-a", "-f", serverPattern]
            try? k.run(); k.waitUntilExit()
            for _ in 0..<40 { if !ping() { break }; Thread.sleep(forTimeInterval: 0.2) }
            Thread.sleep(forTimeInterval: 0.5)
            let ok = ensureServer()
            DispatchQueue.main.async { if ok { self.load() } }
        }
    }

    // ---- ekran paylasimi algilama: ekran yakalayan (Meet/Huddle/Zoom/kayit) bir surec varsa sistem bunu bildirir
    typealias WatcherFn = @convention(c) () -> Bool
    var watcherFn: WatcherFn?
    var shareOn = false, streak = 0
    func startShareWatch() {
        if let h = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_NOW),
           let p = dlsym(h, "SLSIsScreenWatcherPresent") ?? dlsym(h, "CGSIsScreenWatcherPresent") {
            watcherFn = unsafeBitCast(p, to: WatcherFn.self)
        }
        guard watcherFn != nil else { return }
        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in self?.checkShare() }
    }
    func checkShare() {
        guard let f = watcherFn else { return }
        let now = f()
        if now == shareOn { streak = 0; return }
        streak += 1
        // anlik ekran goruntulerinde titremesin: acmak icin ~4 sn, kapatmak icin ~6 sn kararlilik
        if streak >= (now ? 2 : 3) {
            shareOn = now; streak = 0
            web.evaluateJavaScript("window.__screenShare && window.__screenShare(\(now ? "true" : "false"))", completionHandler: nil)
        }
    }

    func pullNotifications() {
        guard let u = URL(string: "http://127.0.0.1:\(port)/api/notify/pull") else { return }
        var req = URLRequest(url: u, timeoutInterval: 5)
        req.setValue(token(), forHTTPHeaderField: "X-Duzen-Token")
        URLSession.shared.dataTask(with: req) { data, _, _ in
            guard let data = data, let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let items = obj["items"] as? [[String: Any]] else { return }
            for it in items {
                let c = UNMutableNotificationContent()
                c.title = it["title"] as? String ?? "Daypad"
                c.body = it["body"] as? String ?? ""
                c.sound = .default
                c.userInfo = ["view": it["view"] as? String ?? "home"]
                let r = UNNotificationRequest(identifier: it["id"] as? String ?? UUID().uuidString, content: c, trigger: nil)
                UNUserNotificationCenter.current().add(r)
            }
        }.resume()
    }
    // Daypad onde olsa da bildirimi goster
    func userNotificationCenter(_ c: UNUserNotificationCenter, willPresent n: UNNotification, withCompletionHandler h: @escaping (UNNotificationPresentationOptions) -> Void) {
        h([.banner, .sound])
    }
    // bildirime tiklaninca: Daypad'i ac ve ilgili ekrana git
    func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse, withCompletionHandler h: @escaping () -> Void) {
        let view = (r.notification.request.content.userInfo["view"] as? String) ?? "home"
        DispatchQueue.main.async {
            self.show()
            let safe = view.filter { $0.isLetter }
            self.web.evaluateJavaScript("try{ show('\(safe)'); }catch(e){}", completionHandler: nil)
        }
        h()
    }

    @objc func reload(_ s: Any?) { load() }
    @objc func zoomIn(_ s: Any?) { web.pageZoom += 0.1 }
    @objc func zoomOut(_ s: Any?) { web.pageZoom = max(0.5, web.pageZoom - 0.1) }
    @objc func zoomReset(_ s: Any?) { web.pageZoom = 1 }
    @objc func closeWin(_ s: Any?) { window.orderOut(nil) }

    func buildMenu() {
        let main = NSMenu()
        func item(_ m: NSMenu, _ t: String, _ a: Selector?, _ k: String, _ mods: NSEvent.ModifierFlags = [.command], target: AnyObject? = nil) {
            let i = NSMenuItem(title: t, action: a, keyEquivalent: k); i.keyEquivalentModifierMask = mods; if let target = target { i.target = target }; m.addItem(i)
        }
        let appM = NSMenu(); let appI = NSMenuItem(); appI.submenu = appM; main.addItem(appI)
        item(appM, "Daypad Hakkında", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), "")
        appM.addItem(.separator())
        item(appM, "Daypad'i Gizle", #selector(NSApplication.hide(_:)), "h")
        item(appM, "Diğerlerini Gizle", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option])
        appM.addItem(.separator())
        item(appM, "Daypad'den Çık", #selector(NSApplication.terminate(_:)), "q")
        let ed = NSMenu(title: "Düzen"); let edI = NSMenuItem(); edI.submenu = ed; main.addItem(edI)
        item(ed, "Geri Al", Selector(("undo:")), "z")
        item(ed, "Yinele", Selector(("redo:")), "z", [.command, .shift])
        ed.addItem(.separator())
        item(ed, "Kes", #selector(NSText.cut(_:)), "x")
        item(ed, "Kopyala", #selector(NSText.copy(_:)), "c")
        item(ed, "Yapıştır", #selector(NSText.paste(_:)), "v")
        item(ed, "Tümünü Seç", #selector(NSText.selectAll(_:)), "a")
        let vw = NSMenu(title: "Görünüm"); let vwI = NSMenuItem(); vwI.submenu = vw; main.addItem(vwI)
        item(vw, "Yeniden Yükle", #selector(reload(_:)), "r", target: self)
        item(vw, "Büyüt", #selector(zoomIn(_:)), "+", target: self)
        item(vw, "Küçült", #selector(zoomOut(_:)), "-", target: self)
        item(vw, "Gerçek Boyut", #selector(zoomReset(_:)), "0", target: self)
        let wn = NSMenu(title: "Pencere"); let wnI = NSMenuItem(); wnI.submenu = wn; main.addItem(wnI)
        item(wn, "Simge Durumuna Küçült", #selector(NSWindow.miniaturize(_:)), "m")
        item(wn, "Pencereyi Kapat", #selector(closeWin(_:)), "w", target: self)
        NSApp.mainMenu = main
        NSApp.windowsMenu = wn
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
