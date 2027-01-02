// One explicit request per process. No event monitors, keyboard input, file
// access, screenshots, background polling, or platform-specific private APIs.
import AppKit
import ApplicationServices

private final class AccessibleElement: ChatElement {
    let element: AXUIElement

    init(_ element: AXUIElement) {
        self.element = element
        AXUIElementSetMessagingTimeout(element, 0.6)
    }

    private func attribute(_ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else { return nil }
        return value
    }

    private func string(_ name: String) -> String {
        let raw = attribute(name)
        return raw as? String ?? (raw as? NSAttributedString)?.string ?? ""
    }

    lazy var role = string("AXRole")
    lazy var identifier = string("AXIdentifier")
    lazy var title = string("AXTitle")
    lazy var label = string("AXDescription")
    lazy var value = string("AXValue")
    var selected: Bool? { attribute("AXSelected") as? Bool }

    func sameElement(as other: ChatElement) -> Bool {
        guard let other = other as? AccessibleElement else { return false }
        return CFEqual(element, other.element)
    }

    func hasOnlyWindow(_ window: AccessibleElement) -> Bool {
        // Compare references only. Never walk any other window's contents.
        guard let windows = attribute("AXWindows") as? NSArray, windows.count == 1,
              let candidate = windows.firstObject,
              CFGetTypeID(candidate as CFTypeRef) == AXUIElementGetTypeID() else { return false }
        return CFEqual(candidate as CFTypeRef, window.element)
    }

    func mainWindow() throws -> AccessibleElement {
        guard let raw = attribute("AXMainWindow"), CFGetTypeID(raw) == AXUIElementGetTypeID()
        else { throw SessionFailure.unavailable }
        let window = AccessibleElement(raw as! AXUIElement)
        guard window.role == "AXWindow",
              window.attribute("AXMinimized") as? Bool != true,
              (window.attribute("AXSheets") as? NSArray)?.count ?? 0 == 0
        else { throw SessionFailure.unavailable }
        return window
    }

    private var frame: CGRect? {
        guard let position = attribute("AXPosition"), CFGetTypeID(position) == AXValueGetTypeID(),
              let size = attribute("AXSize"), CFGetTypeID(size) == AXValueGetTypeID() else { return nil }
        var origin = CGPoint.zero
        var extent = CGSize.zero
        guard AXValueGetValue(position as! AXValue, .cgPoint, &origin),
              AXValueGetValue(size as! AXValue, .cgSize, &extent),
              extent.width > 0, extent.height > 0 else { return nil }
        return CGRect(origin: origin, size: extent)
    }

    func children(visibleOnly: Bool) throws -> [ChatElement] {
        guard let collection = childCollection(visibleOnly: visibleOnly, read: { attribute($0) as? NSArray })
            else { return [] }
        guard collection.rows.count <= 800 else { throw SessionFailure.unavailable }
        let clip = collection.clip ? frame : nil
        if collection.clip && clip == nil { return [] }
        var result = [ChatElement]()
        for object in collection.rows {
            guard CFGetTypeID(object as CFTypeRef) == AXUIElementGetTypeID() else { continue }
            let child = AccessibleElement(object as! AXUIElement)
            if let clip = clip {
                // Some clients publish only AXChildren, including rows
                // outside the viewport. Do not extract text from those.
                guard let rect = child.frame, clip.intersects(rect) else { continue }
            }
            result.append(child)
        }
        return result
    }

    func select(name: String, in container: ChatElement?) -> Bool {
        guard ["AXRow", "AXListItem"].contains(role) || identifier.hasPrefix("session_item_") else { return false }
        // A recycled sidebar row can keep its identifier and empty title while
        // a child label changes. Read the binding again without cached values.
        let live = AccessibleElement(element)
        guard live.role == role, live.identifier == identifier,
              (try? live.sessionName()) == name, live.isGroup == isGroup else { return false }
        func writable(_ node: AXUIElement, _ key: String) -> Bool {
            var flag = DarwinBoolean(false)
            return AXUIElementIsAttributeSettable(node, key as CFString, &flag) == .success && flag.boolValue
        }
        if writable(element, "AXSelected") {
            return AXUIElementSetAttributeValue(element, "AXSelected" as CFString, kCFBooleanTrue) == .success
        }
        if let list = container as? AccessibleElement, role == "AXRow" || role == "AXListItem" {
            let key = role == "AXRow" ? "AXSelectedRows" : "AXSelectedChildren"
            if writable(list.element, key) {
                return AXUIElementSetAttributeValue(list.element, key as CFString, [element] as CFArray) == .success
            }
        }
        var actions: CFArray?
        guard AXUIElementCopyActionNames(element, &actions) == .success,
              (actions as? [String])?.contains("AXPress") == true else { return false }
        return AXUIElementPerformAction(element, "AXPress" as CFString) == .success
    }
}

@main
enum SessionTool {
    private static func handle(_ args: [String]) throws -> [String: Any] {
        let clients = ["WeChat": "com.tencent.xinWeChat", "QQ": "com.tencent.qq"]
        let command = try SessionCommand(arguments: args)
        guard let identifier = clients[args[1]] else { throw SessionFailure.invalid }
        let trusted: Bool
        if command == .request {
            // The UI exposes this command only via the user's permission button.
            // The prompt is asynchronous; the next status call sees the decision.
            let prompt = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
            trusted = AXIsProcessTrustedWithOptions([prompt: true] as CFDictionary)
        } else {
            trusted = AXIsProcessTrusted()
        }
        let apps = NSRunningApplication.runningApplications(withBundleIdentifier: identifier)
            .filter { !$0.isTerminated && $0.processIdentifier > 0 }
        if command == .status || command == .request {
            return ["ok": true, "running": !apps.isEmpty, "trusted": trusted]
        }
        guard trusted else { throw SessionFailure.permission }
        guard let app = apps.first else { throw SessionFailure.not_running }
        guard apps.count == 1, !app.isHidden else { throw SessionFailure.unavailable }
        let root = AccessibleElement(AXUIElementCreateApplication(app.processIdentifier))
        let firstWindow = try root.mainWindow()
        // Requests are separate launches. Only use stable client and
        // window metadata across processes, never the helper's object hashes.
        let context = [identifier, String(app.processIdentifier),
                       String(app.launchDate?.timeIntervalSince1970 ?? 0),
                       firstWindow.identifier].joined(separator: "/")

        func currentWindow() throws -> AccessibleElement {
            guard !app.isTerminated, !app.isHidden else { throw SessionFailure.stale }
            let window = try root.mainWindow()
            guard CFEqual(firstWindow.element, window.element) else { throw SessionFailure.stale }
            return window
        }

        func verifyContinuationWindow(_ window: AccessibleElement) throws {
            guard window.identifier == firstWindow.identifier else { throw SessionFailure.stale }
            if window.identifier.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
               !root.hasOnlyWindow(window) { throw SessionFailure.ambiguous_window }
        }

        func snapshot() throws -> SessionWindow {
            let window = try currentWindow()
            if command == .extend { try verifyContinuationWindow(window) }
            return try SessionWindow(context: context, window: window)
        }

        if command == .list {
            let active = try snapshot()
            guard !active.entries.isEmpty || active.omittedNames > 0 else { throw SessionFailure.unavailable }
            return active.listResult { try verifyContinuationWindow(currentWindow()) }
        }
        if command == .extend { return try SessionWindow.extend(args[2], snapshot: snapshot) }
        guard command == .read else { throw SessionFailure.invalid }
        return try SessionWindow.read(args[2], snapshot: snapshot)
    }

    static func main() {
        do {
            let result = try handle(Array(CommandLine.arguments.dropFirst()))
            let data = try JSONSerialization.data(withJSONObject: result)
            guard data.count <= 4 * 1024 * 1024 else { throw SessionFailure.unavailable }
            FileHandle.standardOutput.write(data)
        } catch {
            let issue = error as? SessionFailure ?? .unavailable
            let result: [String: Any] = ["ok": false, "code": issue.rawValue, "error": issue.help]
            if let data = try? JSONSerialization.data(withJSONObject: result) {
                FileHandle.standardOutput.write(data)
            }
            exit(1)
        }
    }
}
