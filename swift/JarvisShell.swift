// swift/JarvisShell.swift
// The native Jarvis shell. It replaces only the UI: the Python app keeps the tools, Gemini Live, the
// DeepSeek loop, memory, background tasks, safety rules and the phone page, and this shell talks to
// it on 127.0.0.1 (the port comes from ~/.jarvis-mac/settings.json, default 8765).
//
// Piece 1: menu-bar item, card, text box, Enter sends, reply shown.
// Piece 2: the card follows the engine while it works (phase, live step list), shows the Yes/No row
// when a delete-style action needs your OK, and shows the final answer even when the request takes
// longer than one request cycle.
//
// In the packaged app (package/build_app.sh) the Python engine lives inside this bundle at
// Contents/Resources/engine/JarvisEngine, and this file starts and stops it. From a checkout the shell
// only talks to a Jarvis the user started by hand.
//
// Build with swift/build.sh. Uncompiled on the side that wrote it: plain AppKit, and the panel is the
// API shape probe/PanelProbe.swift proved on macOS 27 (borderless NSPanel subclass, canBecomeKey
// true, makeKeyAndOrderFront + activate, then makeFirstResponder on the text field).

import AppKit
import Foundation

func homePath(_ name: String) -> String {
    return (NSHomeDirectory() as NSString).appendingPathComponent(".jarvis-mac/" + name)
}

func readToken() -> String {
    if let t = try? String(contentsOfFile: homePath("token"), encoding: .utf8) {
        return t.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    return ""
}

func engineBase() -> String {
    if let d = try? Data(contentsOf: URL(fileURLWithPath: homePath("settings.json"))),
       let any = try? JSONSerialization.jsonObject(with: d),
       let obj = any as? [String: Any],
       let port = obj["remote_port"] as? Int, port > 0 {
        return "http://127.0.0.1:" + String(port)
    }
    return "http://127.0.0.1:8765"
}

final class CardPanel: NSPanel {
    override var canBecomeKey: Bool { return true }
    override var canBecomeMain: Bool { return false }
}

final class Shell: NSObject, NSApplicationDelegate {
    static var shared: Shell?

    var statusItem: NSStatusItem?
    var panel: CardPanel?
    var field: NSTextField?
    var titleLabel: NSTextField?
    var replyLabel: NSTextField?
    var stepsLabel: NSTextField?
    var confirmLabel: NSTextField?
    var yesButton: NSButton?
    var noButton: NSButton?
    var monitor: Any?
    var pollTimer: Timer?

    var confirmID: String = ""
    var inFlight: Bool = false
    var shownReply: String = ""
    var engineProcess: Process?
    var startingEngine: Bool = false

    func applicationDidFinishLaunching(_ note: Notification) {
        buildStatusItem()
        buildCard()
        startEngineIfNeeded()
        pollTimer = Timer.scheduledTimer(withTimeInterval: 0.7, repeats: true) { [weak self] _ in
            self?.poll()
        }
        if let t = pollTimer {
            RunLoop.main.add(t, forMode: .common)
        }
    }

    // ----- menu bar -----
    func buildStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "◎J"   // distinct from the Python app's item, which shows ◎ plus its status
        let menu = NSMenu()
        let openItem = NSMenuItem(title: "Open card", action: #selector(showCard), keyEquivalent: "o")
        openItem.target = self
        menu.addItem(openItem)
        menu.addItem(NSMenuItem.separator())
        let quit = NSMenuItem(title: "Quit Jarvis Shell", action: #selector(quit), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)
        item.menu = menu
        statusItem = item
    }

    // ----- the card -----
    func buildCard() {
        let p = CardPanel(contentRect: NSRect(x: 0, y: 0, width: 460, height: 344),
                          styleMask: [.borderless], backing: .buffered, defer: false)
        p.isFloatingPanel = true
        p.level = .floating
        p.isMovableByWindowBackground = true
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.backgroundColor = NSColor(calibratedWhite: 0.07, alpha: 1)
        p.isOpaque = true
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]

        let bg = NSView(frame: NSRect(x: 0, y: 0, width: 460, height: 344))
        p.contentView = bg

        let title = NSTextField(labelWithString: "Jarvis")
        title.frame = NSRect(x: 18, y: 312, width: 360, height: 18)
        title.font = NSFont.boldSystemFont(ofSize: 13)
        title.textColor = NSColor.white
        bg.addSubview(title)

        let close = NSButton(title: "✕", target: self, action: #selector(hideCard))
        close.frame = NSRect(x: 418, y: 308, width: 26, height: 22)
        close.isBordered = false
        close.contentTintColor = NSColor(calibratedWhite: 0.7, alpha: 1)
        bg.addSubview(close)

        let reply = NSTextField(wrappingLabelWithString: "Type a request and press Enter.")
        reply.frame = NSRect(x: 18, y: 248, width: 424, height: 56)
        reply.font = NSFont.systemFont(ofSize: 12)
        reply.textColor = NSColor(calibratedWhite: 0.88, alpha: 1)
        reply.maximumNumberOfLines = 3
        reply.lineBreakMode = .byWordWrapping
        bg.addSubview(reply)

        let steps = NSTextField(wrappingLabelWithString: "")
        steps.frame = NSRect(x: 18, y: 138, width: 424, height: 100)
        steps.font = NSFont.monospacedSystemFont(ofSize: 10.5, weight: .regular)
        steps.textColor = NSColor(calibratedRed: 0.5, green: 0.85, blue: 1.0, alpha: 1)
        steps.maximumNumberOfLines = 7
        steps.lineBreakMode = .byWordWrapping
        bg.addSubview(steps)

        let clabel = NSTextField(labelWithString: "")
        clabel.frame = NSRect(x: 18, y: 108, width: 424, height: 18)
        clabel.font = NSFont.systemFont(ofSize: 12)
        clabel.textColor = NSColor(calibratedRed: 1.0, green: 0.62, blue: 0.04, alpha: 1)
        clabel.isHidden = true
        bg.addSubview(clabel)

        let yes = NSButton(title: "Yes, do it", target: self, action: #selector(answerYes))
        yes.frame = NSRect(x: 18, y: 76, width: 100, height: 26)
        yes.bezelStyle = .rounded
        yes.isHidden = true
        bg.addSubview(yes)

        let no = NSButton(title: "No", target: self, action: #selector(answerNo))
        no.frame = NSRect(x: 126, y: 76, width: 72, height: 26)
        no.bezelStyle = .rounded
        no.isHidden = true
        bg.addSubview(no)

        let f = NSTextField(frame: NSRect(x: 18, y: 42, width: 424, height: 26))
        f.isEditable = true
        f.isBordered = true
        f.bezelStyle = .roundedBezel
        f.font = NSFont.systemFont(ofSize: 13)
        f.placeholderString = "Ask Jarvis…"
        f.target = self
        f.action = #selector(send)
        bg.addSubview(f)

        let hint = NSTextField(labelWithString: "Enter sends · Esc hides · drag the card to move it")
        hint.frame = NSRect(x: 18, y: 16, width: 424, height: 16)
        hint.font = NSFont.systemFont(ofSize: 10)
        hint.textColor = NSColor(calibratedWhite: 0.55, alpha: 1)
        bg.addSubview(hint)

        panel = p
        field = f
        titleLabel = title
        replyLabel = reply
        stepsLabel = steps
        confirmLabel = clabel
        yesButton = yes
        noButton = no
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self = self else { return event }
            if event.keyCode == 53 && self.panel?.isKeyWindow == true {
                self.hideCard()
                return nil
            }
            return event
        }
    }

    @objc func showCard() {
        guard let p = panel else { return }
        if let vf = NSScreen.main?.visibleFrame {
            p.setFrameTopLeftPoint(NSPoint(x: vf.minX + 24, y: vf.maxY - 24))
        }
        p.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        if let f = field {
            _ = p.makeFirstResponder(f)
        }
        poll()
    }

    @objc func hideCard() {
        panel?.orderOut(nil)
    }

    @objc func quit() {
        if let p = engineProcess, p.isRunning {
            p.terminate()
        }
        NSApp.terminate(nil)
    }

    // ----- the Python engine that lives inside this app bundle -----
    func bundledEnginePath() -> String? {
        guard let res = Bundle.main.resourceURL else { return nil }
        let path = res.appendingPathComponent("engine/JarvisEngine").path
        return FileManager.default.isExecutableFile(atPath: path) ? path : nil
    }

    func engineAnswers(_ done: @escaping (Bool) -> Void) {
        guard let url = URL(string: engineBase() + "/api/status") else {
            done(false)
            return
        }
        var req = URLRequest(url: url)
        req.timeoutInterval = 1.5
        let tok = readToken()
        if !tok.isEmpty {
            req.setValue("Bearer " + tok, forHTTPHeaderField: "Authorization")
        }
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
            done(code == 200 || code == 403)   // 403 means it is up but has not written its token yet
        }.resume()
    }

    func startEngineIfNeeded() {
        guard let path = bundledEnginePath() else { return }
        engineAnswers { [weak self] up in
            guard let self = self, !up else { return }
            let dir = homePath("")
            try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
            let log = homePath("engine.log")
            if !FileManager.default.fileExists(atPath: log) {
                FileManager.default.createFile(atPath: log, contents: nil)
            }
            let p = Process()
            p.executableURL = URL(fileURLWithPath: path)
            p.currentDirectoryURL = URL(fileURLWithPath: path).deletingLastPathComponent()
            if let h = FileHandle(forWritingAtPath: log) {
                p.standardOutput = h
                p.standardError = h
            }
            do {
                try p.run()
                self.engineProcess = p
                self.startingEngine = true
                DispatchQueue.main.async {
                    self.titleLabel?.stringValue = "Jarvis · starting"
                    self.replyLabel?.stringValue = "Starting Jarvis… the first start takes a few seconds."
                }
            } catch {
                self.titleLabel?.stringValue = "Jarvis · not running"
                self.replyLabel?.stringValue = "Could not start the engine inside the app: " + error.localizedDescription
            }
        }
    }

    // ----- sending a request -----
    @objc func send() {
        guard let f = field else { return }
        let text = f.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return }
        let tok = readToken()
        if tok.isEmpty {
            replyLabel?.stringValue = "No token yet at ~/.jarvis-mac/token. Start Jarvis once, then send this again."
            return
        }
        guard let url = URL(string: engineBase() + "/api/command") else { return }
        f.stringValue = ""
        inFlight = true
        shownReply = ""
        replyLabel?.stringValue = "Working…"
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 40
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer " + tok, forHTTPHeaderField: "Authorization")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["text": text])
        URLSession.shared.dataTask(with: req) { [weak self] data, _, err in
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.inFlight = false
                if let e = err {
                    self.show("Jarvis is not answering on " + engineBase() + " (" + e.localizedDescription + "). Start Jarvis, then try again.")
                    return
                }
                if let d = data,
                   let any = try? JSONSerialization.jsonObject(with: d),
                   let obj = any as? [String: Any],
                   let said = obj["said"] as? String, !said.isEmpty {
                    self.show(said)
                } else {
                    self.show("No reply.")
                }
            }
        }.resume()
    }

    func show(_ text: String) {
        shownReply = text
        replyLabel?.stringValue = text
    }

    // ----- answering a confirmation from the card -----
    @objc func answerYes() {
        answer(true)
    }

    @objc func answerNo() {
        answer(false)
    }

    func answer(_ yes: Bool) {
        let cid = confirmID
        if cid.isEmpty { return }
        confirmID = ""
        hideConfirmRow()
        guard let url = URL(string: engineBase() + "/api/confirm") else { return }
        let tok = readToken()
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 15
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer " + tok, forHTTPHeaderField: "Authorization")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["id": cid, "yes": yes])
        URLSession.shared.dataTask(with: req) { _, _, _ in }.resume()
        if let f = field, let p = panel {
            _ = p.makeFirstResponder(f)
        }
    }

    func hideConfirmRow() {
        confirmLabel?.isHidden = true
        yesButton?.isHidden = true
        noButton?.isHidden = true
    }

    // ----- following the engine while it works -----
    func poll() {
        guard let p = panel, p.isVisible else { return }
        let tok = readToken()
        if tok.isEmpty {
            titleLabel?.stringValue = startingEngine ? "Jarvis · starting" : "Jarvis · no token yet"
            if shownReply.isEmpty {
                replyLabel?.stringValue = startingEngine ? "Starting Jarvis…" : "Waiting for Jarvis to write ~/.jarvis-mac/token."
            }
            return
        }
        startingEngine = false
        guard let url = URL(string: engineBase() + "/api/status") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 8
        req.setValue("Bearer " + tok, forHTTPHeaderField: "Authorization")
        URLSession.shared.dataTask(with: req) { [weak self] data, _, _ in
            guard let d = data,
                  let any = try? JSONSerialization.jsonObject(with: d),
                  let obj = any as? [String: Any] else { return }
            DispatchQueue.main.async {
                self?.applyStatus(obj)
            }
        }.resume()
    }

    func applyStatus(_ obj: [String: Any]) {
        let phase = (obj["phase"] as? String) ?? "idle"
        titleLabel?.stringValue = "Jarvis · " + phase

        var lines: [String] = []
        if let prog = obj["progress"] as? String, !prog.isEmpty {
            lines.append(prog)
        }
        if let steps = obj["steps"] as? [[String: Any]] {
            for s in steps.suffix(4) {
                let text = (s["text"] as? String) ?? ""
                let st = (s["status"] as? String) ?? ""
                let mark = st == "done" ? "✓" : (st == "fail" ? "✕" : "•")
                lines.append(mark + " " + text)
            }
        }
        stepsLabel?.stringValue = lines.joined(separator: "\n")

        if let c = obj["confirm"] as? [String: Any], let cid = c["id"] as? String {
            confirmID = cid
            confirmLabel?.stringValue = "Needs your OK: " + ((c["title"] as? String) ?? "confirm")
            confirmLabel?.isHidden = false
            yesButton?.isHidden = false
            noButton?.isHidden = false
        } else if !confirmID.isEmpty {
            confirmID = ""
            hideConfirmRow()
        }

        if !inFlight, let said = obj["jarvis"] as? String, !said.isEmpty, said != shownReply {
            show(said)
        }
        if let e = obj["error"] as? String, !e.isEmpty, !inFlight {
            replyLabel?.stringValue = e
        }
    }
}

// Entry point: plain top-level code, because a single file built with swiftc is already the main file.
func runShell() {
    let app = NSApplication.shared
    _ = app.setActivationPolicy(.accessory)
    let shell = Shell()
    Shell.shared = shell
    app.delegate = shell
    app.run()
}

runShell()
