// probe/PanelProbe.swift
// One-file probe for the Jarvis card. No dependencies, no Xcode project, not part of the app.
//
//   swiftc -O probe/PanelProbe.swift -o /tmp/panelprobe && /tmp/panelprobe
//
// It answers the questions that made versions 0.6.1 and 0.6.2 fail on a real Mac:
//   1. Can a frameless borderless panel become the key window and take typing?
//   2. Does the panel drag by its background while a text field sits inside it?
//   3. Does a nonactivating panel still take typing, and what happens to the app that had focus?
//   4. What level and style mask does it get, and does it survive losing focus?
//
// Esc or Ctrl+C finishes and prints the result. It also reports on its own after 3 minutes.

import AppKit
import Dispatch

final class ProbePanel: NSPanel {
    var allowKey = true
    override var canBecomeKey: Bool { return allowKey }
    override var canBecomeMain: Bool { return false }
}

final class Probe: NSObject, NSApplicationDelegate {
    static var shared: Probe?

    let panel: ProbePanel = ProbePanel(contentRect: NSRect(x: 0, y: 0, width: 480, height: 232),
                                       styleMask: [.borderless], backing: .buffered, defer: false)
    let field: NSTextField = NSTextField(frame: NSRect(x: 20, y: 80, width: 440, height: 24))
    let status: NSTextField = NSTextField(labelWithString: "")

    var monitor: Any?
    var timer: Timer?
    var sigint: DispatchSourceSignal?
    var started: Date = Date()
    var keyEvents: Int = 0
    var typed: String = ""
    var everKey: Bool = false
    var lastKey: Bool = false
    var gotEditor: Bool = false
    var moved: Bool = false
    var lostKeyOnce: Bool = false
    var visibleAfterLoss: Bool = true
    var nonactivating: Bool = false
    var keysWhileNonactivating: Int = 0
    var finished: Bool = false

    func applicationDidFinishLaunching(_ note: Notification) {
        header()
        buildUI()
        buildObservers()
        startSignalHandler()
        showPanel()
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in
            self?.tick()
        }
        if let t = timer { RunLoop.main.add(t, forMode: .common) }
    }

    func header() {
        print("=== JARVIS PANEL PROBE ===")
        print("macOS: \(ProcessInfo.processInfo.operatingSystemVersionString)")
        print("bundle: \(Bundle.main.bundleIdentifier ?? "(none: a bare binary)")")
        print("activation policy: \(NSApp.activationPolicy().rawValue)  (0 regular, 1 accessory, 2 prohibited)")
        print("frontmost app before we showed the panel: \(NSWorkspace.shared.frontmostApplication?.localizedName ?? "?")")
        print("")
        print("Type a few letters in the box. Drag the dark area to move the panel.")
        print("Cmd+N switches to a nonactivating panel: type again after that.")
        print("Esc or Ctrl+C finishes and prints the result. Auto-report after 3 minutes.")
        print("")
    }

    func buildUI() {
        let bg = NSView(frame: NSRect(x: 0, y: 0, width: 480, height: 232))
        panel.contentView = bg
        panel.backgroundColor = NSColor(calibratedWhite: 0.08, alpha: 1)
        panel.isOpaque = true

        let title = NSTextField(labelWithString: "Jarvis panel probe")
        title.frame = NSRect(x: 20, y: 198, width: 440, height: 18)
        title.font = NSFont.boldSystemFont(ofSize: 13)
        title.textColor = NSColor.white
        bg.addSubview(title)

        let l1 = NSTextField(labelWithString: "1. Click the box and type a few letters.    2. Drag the dark area to move the panel.")
        l1.frame = NSRect(x: 20, y: 176, width: 440, height: 16)
        l1.font = NSFont.systemFont(ofSize: 11)
        l1.textColor = NSColor(calibratedWhite: 0.8, alpha: 1)
        bg.addSubview(l1)

        let l2 = NSTextField(labelWithString: "3. Cmd+N for a nonactivating panel, then type again.    4. Esc or Ctrl+C to finish.")
        l2.frame = NSRect(x: 20, y: 156, width: 440, height: 16)
        l2.font = NSFont.systemFont(ofSize: 11)
        l2.textColor = NSColor(calibratedWhite: 0.8, alpha: 1)
        bg.addSubview(l2)

        field.isEditable = true
        field.isBordered = true
        field.bezelStyle = .roundedBezel
        field.font = NSFont.systemFont(ofSize: 13)
        field.placeholderString = "type here"
        field.stringValue = ""
        bg.addSubview(field)

        status.frame = NSRect(x: 20, y: 44, width: 440, height: 16)
        status.font = NSFont.monospacedSystemFont(ofSize: 10, weight: .regular)
        status.textColor = NSColor(calibratedRed: 0.5, green: 0.85, blue: 1.0, alpha: 1)
        status.stringValue = "starting"
        bg.addSubview(status)
    }

    func buildObservers() {
        let c = NotificationCenter.default
        c.addObserver(forName: NSControl.textDidChangeNotification, object: field, queue: .main) { [weak self] _ in
            guard let self = self else { return }
            self.typed = self.field.stringValue
            print("typed: \"\(self.typed)\"")
        }
        c.addObserver(forName: NSWindow.willMoveNotification, object: panel, queue: .main) { _ in
            print("drag started")
        }
        c.addObserver(forName: NSWindow.didMoveNotification, object: panel, queue: .main) { [weak self] _ in
            guard let self = self else { return }
            self.moved = true
            print("moved to \(Int(self.panel.frame.origin.x)),\(Int(self.panel.frame.origin.y))")
        }
        c.addObserver(forName: NSWindow.didBecomeKeyNotification, object: panel, queue: .main) { _ in
            print("panel became key")
        }
        c.addObserver(forName: NSWindow.didResignKeyNotification, object: panel, queue: .main) { [weak self] _ in
            guard let self = self else { return }
            self.lostKeyOnce = true
            self.visibleAfterLoss = self.panel.isVisible
            print("panel lost key, still visible: \(self.panel.isVisible)")
        }
        c.addObserver(forName: NSWindow.willCloseNotification, object: panel, queue: .main) { [weak self] _ in
            self?.finish("window closed")
        }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self = self else { return event }
            self.keyEvents += 1
            if self.nonactivating { self.keysWhileNonactivating += 1 }
            if event.keyCode == 53 {
                self.finish("Escape")
                return nil
            }
            if event.modifierFlags.contains(.command) && (event.charactersIgnoringModifiers ?? "") == "n" {
                self.toggleNonactivating()
                return nil
            }
            print("keyDown code \(event.keyCode) chars \(event.charactersIgnoringModifiers ?? "")")
            return event
        }
    }

    func startSignalHandler() {
        _ = signal(SIGINT, SIG_IGN)
        let src = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
        src.setEventHandler { [weak self] in
            self?.finish("Ctrl+C")
        }
        src.resume()
        sigint = src
    }

    func showPanel() {
        panel.isFloatingPanel = true
        panel.level = .floating
        panel.isMovableByWindowBackground = true
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.center()
        panel.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        _ = panel.makeFirstResponder(field)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            guard let self = self else { return }
            self.everKey = self.panel.isKeyWindow
            self.lastKey = self.everKey
            self.gotEditor = self.field.currentEditor() != nil
            print("after showing: app active \(NSApp.isActive), panel key \(self.everKey), field editor \(self.gotEditor), visible \(self.panel.isVisible)")
        }
    }

    func toggleNonactivating() {
        nonactivating = !nonactivating
        var m = panel.styleMask
        if nonactivating { m.insert(.nonactivatingPanel) } else { m.remove(.nonactivatingPanel) }
        panel.styleMask = m
        keysWhileNonactivating = 0
        print("style mask now: \(describeMask(panel.styleMask))")
        if nonactivating {
            panel.orderFrontRegardless()
        } else {
            panel.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
        _ = panel.makeFirstResponder(field)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
            guard let self = self else { return }
            print("after toggle: app active \(NSApp.isActive), panel key \(self.panel.isKeyWindow), field editor \(self.field.currentEditor() != nil)")
        }
    }

    func tick() {
        let key = panel.isKeyWindow
        if key {
            everKey = true
            if !lastKey { print("tick: panel is key") }
        } else if lastKey {
            lostKeyOnce = true
            visibleAfterLoss = panel.isVisible
            print("tick: panel lost key, still visible: \(panel.isVisible)")
        }
        lastKey = key
        if field.currentEditor() != nil { gotEditor = true }
        let secs = Int(Date().timeIntervalSince(started))
        let mode = nonactivating ? "nonactivating" : "plain"
        status.stringValue = "key \(key ? "yes" : "no")  active \(NSApp.isActive ? "yes" : "no")  keys \(keyEvents)  \(mode)  \(secs)s"
        if secs > 180 { finish("3 minutes up") }
    }

    func describeMask(_ m: NSWindow.StyleMask) -> String {
        var parts: [String] = []
        if m.contains(.borderless) { parts.append("borderless") }
        if m.contains(.titled) { parts.append("titled") }
        if m.contains(.nonactivatingPanel) { parts.append("nonactivatingPanel") }
        if m.contains(.resizable) { parts.append("resizable") }
        if m.contains(.fullSizeContentView) { parts.append("fullSizeContentView") }
        if parts.isEmpty { parts.append("none of the usual flags") }
        return parts.joined(separator: ",")
    }

    func row(_ name: String, _ value: String) {
        var n = name
        while n.count < 40 { n += " " }
        print(n + value)
    }

    func yesno(_ b: Bool) -> String { return b ? "YES" : "no" }

    func finish(_ reason: String) {
        if finished { return }
        finished = true
        timer?.invalidate()
        if let m = monitor { NSEvent.removeMonitor(m) }
        print("")
        print("=== PROBE RESULT (\(reason)) ===")
        row("macOS", ProcessInfo.processInfo.operatingSystemVersionString)
        row("panel level", "\(panel.level.rawValue) (floating is \(NSWindow.Level.floating.rawValue))")
        row("style mask", "0x" + String(panel.styleMask.rawValue, radix: 16) + " " + describeMask(panel.styleMask))
        row("isMovableByWindowBackground", "\(panel.isMovableByWindowBackground)")
        row("hidesOnDeactivate", "\(panel.hidesOnDeactivate)")
        row("canBecomeKey honoured (panel was key)", yesno(everKey))
        row("text field got a field editor", yesno(gotEditor))
        row("keystrokes reached the app", "\(keyEvents)")
        row("typing landed in the field", typed.isEmpty ? "nothing typed" : "yes: \"\(typed)\"")
        row("drag moved the panel", moved ? "yes" : "not tested")
        row("survived losing key", lostKeyOnce ? yesno(visibleAfterLoss && panel.isVisible) : "not tested")
        row("nonactivating style", nonactivating ? "tested, keys while nonactivating \(keysWhileNonactivating)" : "not tested")
        var gaps: [String] = []
        if !everKey { gaps.append("the panel never became key") }
        if !gotEditor { gaps.append("the text field never got a field editor") }
        if typed.isEmpty { gaps.append("no typing landed") }
        if !moved { gaps.append("drag not tested") }
        if !panel.isVisible { gaps.append("the panel is not visible any more") }
        print("")
        if gaps.isEmpty {
            print("SUMMARY: PASS - a frameless borderless panel takes the keyboard and drags on this Mac.")
        } else {
            print("SUMMARY: FAIL - " + gaps.joined(separator: "; ") + ".")
        }
        print("Paste from === PROBE RESULT === to the SUMMARY line.")
        NSApp.terminate(nil)
    }
}

// Entry point. Plain top-level code on purpose: a single file built with `swiftc` is already the
// main file, so an @main type here is rejected ("'main' attribute cannot be used in a module that
// contains top-level code"). This form compiles with the plain command in probe/README.md.
func runProbe() {
    let app = NSApplication.shared
    _ = app.setActivationPolicy(.accessory)
    let probe = Probe()
    Probe.shared = probe
    app.delegate = probe
    app.run()
}

runProbe()
