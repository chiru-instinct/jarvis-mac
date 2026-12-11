// swift/JarvisShell.swift
// Piece 1 of the native Jarvis shell: a menu-bar item and the card, talking to the Python engine
// over loopback. The Python app keeps the tools, Gemini Live, the DeepSeek loop, memory, safety and
// the phone page; this file only draws the menu bar and the card.
//
// Build with swift/build.sh. Uncompiled on the side that wrote it: plain AppKit only, and the panel
// uses exactly the API shape the probe (probe/PanelProbe.swift) proved on macOS 27: a borderless
// NSPanel subclass whose canBecomeKey returns true, makeKeyAndOrderFront + activate, then
// makeFirstResponder on the text field.

import AppKit
import Foundation

let API_BASE = "http://127.0.0.1:8765"

func tokenPath() -> String {
    return (NSHomeDirectory() as NSString).appendingPathComponent(".jarvis-mac/token")
}

func readToken() -> String {
    if let t = try? String(contentsOfFile: tokenPath(), encoding: .utf8) {
        return t.trimmingCharacters(in: .whitespacesAndNewlines)
    }
    return ""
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
    var reply: NSTextField?
    var monitor: Any?

    func applicationDidFinishLaunching(_ note: Notification) {
        buildStatusItem()
        buildCard()
    }

    // ----- menu bar -----
    func buildStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "◎"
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
        let p = CardPanel(contentRect: NSRect(x: 0, y: 0, width: 460, height: 196),
                          styleMask: [.borderless], backing: .buffered, defer: false)
        p.isFloatingPanel = true
        p.level = .floating
        p.isMovableByWindowBackground = true
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.backgroundColor = NSColor(calibratedWhite: 0.07, alpha: 1)
        p.isOpaque = true
        p.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]

        let bg = NSView(frame: NSRect(x: 0, y: 0, width: 460, height: 196))
        p.contentView = bg

        let title = NSTextField(labelWithString: "Jarvis")
        title.frame = NSRect(x: 18, y: 162, width: 260, height: 18)
        title.font = NSFont.boldSystemFont(ofSize: 13)
        title.textColor = NSColor.white
        bg.addSubview(title)

        let close = NSButton(title: "✕", target: self, action: #selector(hideCard))
        close.frame = NSRect(x: 418, y: 158, width: 26, height: 22)
        close.isBordered = false
        close.contentTintColor = NSColor(calibratedWhite: 0.7, alpha: 1)
        bg.addSubview(close)

        let r = NSTextField(wrappingLabelWithString: "Type a request and press Enter.")
        r.frame = NSRect(x: 18, y: 96, width: 424, height: 58)
        r.font = NSFont.systemFont(ofSize: 12)
        r.textColor = NSColor(calibratedWhite: 0.85, alpha: 1)
        bg.addSubview(r)

        let f = NSTextField(frame: NSRect(x: 18, y: 58, width: 424, height: 26))
        f.isEditable = true
        f.isBordered = true
        f.bezelStyle = .roundedBezel
        f.font = NSFont.systemFont(ofSize: 13)
        f.placeholderString = "Ask Jarvis…"
        f.target = self
        f.action = #selector(send)
        bg.addSubview(f)

        let hint = NSTextField(labelWithString: "Enter sends · Esc hides · drag the card to move it")
        hint.frame = NSRect(x: 18, y: 28, width: 424, height: 16)
        hint.font = NSFont.systemFont(ofSize: 10)
        hint.textColor = NSColor(calibratedWhite: 0.55, alpha: 1)
        bg.addSubview(hint)

        panel = p
        field = f
        reply = r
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
    }

    @objc func hideCard() {
        panel?.orderOut(nil)
    }

    @objc func quit() {
        NSApp.terminate(nil)
    }

    // ----- one request, one reply -----
    @objc func send() {
        guard let f = field else { return }
        let text = f.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return }
        f.stringValue = ""
        let tok = readToken()
        if tok.isEmpty {
            reply?.stringValue = "No token yet at ~/.jarvis-mac/token. Start Jarvis once, then send this again."
            return
        }
        guard let url = URL(string: API_BASE + "/api/command") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 40
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer " + tok, forHTTPHeaderField: "Authorization")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["text": text])
        reply?.stringValue = "Working…"
        URLSession.shared.dataTask(with: req) { [weak self] data, _, err in
            var out = ""
            if let e = err {
                out = "Jarvis is not answering on 127.0.0.1:8765 (" + e.localizedDescription + "). Start Jarvis, then try again."
            } else if let d = data,
                      let any = try? JSONSerialization.jsonObject(with: d),
                      let obj = any as? [String: Any] {
                if let said = obj["said"] as? String, !said.isEmpty {
                    out = said
                } else if let status = obj["status"] as? String {
                    out = status
                } else {
                    out = "No reply."
                }
            } else if let d = data, let s = String(data: d, encoding: .utf8) {
                out = s
            } else {
                out = "No reply."
            }
            DispatchQueue.main.async {
                self?.reply?.stringValue = out
            }
        }.resume()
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
