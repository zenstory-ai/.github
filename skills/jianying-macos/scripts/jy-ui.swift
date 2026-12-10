import AppKit
import CoreGraphics

let editorBundle = "com.lemon.lvpro"
let usage = """
jy-ui [--dry-run] ACTION ...
jy-ui --check
Coordinates match a full main-display screenshot resized to width 1600.
Actions: c x y (click), d x y (double click), r x y (right click), m x y (move),
         drag x1 y1 x2 y2, scroll pixels, s seconds, p text (clipboard paste),
         k keycode, cmd keycode, shiftcmd keycode (macOS physical key codes).
Only sends events while Jianying Pro is frontmost.
"""
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data(("jy-ui: " + message + "\n").utf8))
    exit(2)
}

let display = CGDisplayBounds(CGMainDisplayID())
let scale = display.width / 1600
var args = Array(CommandLine.arguments.dropFirst())[...]
if args.first == "--help" || args.isEmpty { print(usage); exit(0) }
if args.first == "--check" {
    guard args.count == 1 else { fail("--check takes no arguments") }
    print("frontmost_bundle=\(NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "none")")
    print("main_display=\(Int(display.width))x\(Int(display.height)) normalized_height=\(Int(display.height / scale))")
    print("post_event_access=\(CGPreflightPostEventAccess()) screen_capture_access=\(CGPreflightScreenCaptureAccess())")
    exit(0)
}

enum Action {
    case mouse(String, CGPoint)
    case drag(CGPoint, CGPoint)
    case scroll(Int32)
    case pause(UInt32)
    case paste(String)
    case key(UInt16, CGEventFlags)
}
let dry = args.first == "--dry-run"
if dry { args = args.dropFirst() }

func arg(_ name: String) -> String {
    guard let value = args.popFirst() else { fail("missing \(name)") }
    return value
}
func point() -> CGPoint {
    guard let x = Double(arg("x")), let y = Double(arg("y")),
          x.isFinite, y.isFinite, x >= 0, x < 1600, y >= 0, y < display.height / scale
    else { fail("point outside the normalized main display") }
    return CGPoint(x: display.minX + x * scale, y: display.minY + y * scale)
}

var actions: [Action] = []
while let op = args.popFirst() {
    switch op {
    case "c", "d", "r", "m": actions.append(.mouse(op, point()))
    case "drag":
        let start = point()
        actions.append(.drag(start, point()))
    case "scroll":
        guard let delta = Int32(arg("scroll pixels")) else { fail("invalid scroll distance") }
        actions.append(.scroll(delta))
    case "s":
        guard let seconds = Double(arg("seconds")), seconds.isFinite, (0...60).contains(seconds)
        else { fail("wait must be 0–60 seconds") }
        actions.append(.pause(UInt32(seconds * 1_000_000)))
    case "p": actions.append(.paste(arg("text")))
    case "k", "cmd", "shiftcmd":
        guard let code = UInt16(arg("keycode")), code <= 127 else { fail("invalid key code") }
        let flags: CGEventFlags = op == "k" ? [] : op == "cmd" ? .maskCommand : [.maskCommand, .maskShift]
        actions.append(.key(code, flags))
    default: fail("unknown action: \(op)")
    }
}
guard !actions.isEmpty else { fail("no actions") }
if dry { print("validated \(actions.count) actions; no events posted"); exit(0) }
guard CGPreflightPostEventAccess() else { fail("existing Accessibility permission is required") }

func mouse(_ type: CGEventType, _ p: CGPoint, _ b: CGMouseButton = .left, _ clicks: Int64 = 1) {
    guard let e = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: p, mouseButton: b)
    else { fail("cannot create mouse event") }
    e.flags = []
    e.setIntegerValueField(.mouseEventClickState, value: clicks)
    e.post(tap: .cghidEventTap)
}
func key(_ code: UInt16, _ flags: CGEventFlags) {
    for down in [true, false] {
        guard let e = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down)
        else { fail("cannot create keyboard event") }
        e.flags = flags
        e.post(tap: .cghidEventTap)
        usleep(25_000)
    }
}

for action in actions {
    guard NSWorkspace.shared.frontmostApplication?.bundleIdentifier == editorBundle
    else { fail("Jianying Pro is not frontmost; stopped before next action") }
    switch action {
    case let .mouse(op, p):
        mouse(.mouseMoved, p)
        if op != "m" {
            let right = op == "r"
            let button: CGMouseButton = right ? .right : .left
            for clicks in 1...(op == "d" ? 2 : 1) {
                mouse(right ? .rightMouseDown : .leftMouseDown, p, button, Int64(clicks))
                usleep(25_000)
                mouse(right ? .rightMouseUp : .leftMouseUp, p, button, Int64(clicks))
                usleep(25_000)
            }
        }
    case let .drag(p, q):
        mouse(.mouseMoved, p)
        mouse(.leftMouseDown, p)
        usleep(100_000)
        for j in 1...18 {
            let a = CGFloat(j) / 18
            mouse(.leftMouseDragged, CGPoint(x: p.x + (q.x-p.x)*a, y: p.y + (q.y-p.y)*a))
            usleep(16_000)
        }
        mouse(.leftMouseUp, q)
    case let .scroll(delta):
        CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                wheel1: delta, wheel2: 0, wheel3: 0)?.post(tap: .cghidEventTap)
    case let .pause(duration): usleep(duration)
    case let .paste(text):
        NSPasteboard.general.clearContents()
        guard NSPasteboard.general.setString(text, forType: .string) else { fail("clipboard unavailable") }
        key(9, .maskCommand)
    case let .key(code, flags): key(code, flags)
    }
    usleep(90_000)
}
