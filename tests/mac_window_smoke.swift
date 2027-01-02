// Compiled separately by scripts/smoke_mac_window.py. No documents or services
// belonging to the user are loaded. Browser handoffs are captured in memory.
import AppKit
import WebKit

@main
struct WindowSmoke {
    @MainActor
    static func main() throws {
        let home = URL(string: CommandLine.arguments[1])!
        let routes = WindowRoutes(home)!
        let docs = "https://mac.weixin.qq.com/"
        precondition(routes.destination(home) == .window)
        for invalid in ["http://localhost:8080/", "http://127.0.0.1:0/", "https://127.0.0.1:80/",
                        "http://127.0.0.1:9000/foo", "http://user@127.0.0.1:9000/"] {
            precondition(WindowRoutes(URL(string: invalid)!) == nil)
        }
        for blocked in ["file:///tmp/none", "mailto:test@example.org", "https://mac.weixin.qq.com.evil.invalid/",
                        "javascript:alert(0)", "data:text/plain,hello", home.absoluteString + "api/state",
                        "http://localhost:\(home.port!)/history/ok/report.html",
                        home.absoluteString + "history//report.html", home.absoluteString + "history/x.y/report.html",
                        home.absoluteString + "history/a%2Fb/report.html", home.absoluteString + "history/a/b/report.html",
                        home.absoluteString + "history/a/report.html?x=1", home.absoluteString + "history/a/report.html#x",
                        home.absoluteString + "analysis/report.html?token=test", home.absoluteString + "archive/image.jpg"] {
            precondition(routes.destination(URL(string: blocked)!) == .blocked)
        }

        let folder = FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: folder) }
        let file = folder.appendingPathComponent("合成对话 ' #1.txt")
        try "·小甲\n2026年10月8日 08:30\n早上好\n\n·小乙\n2026年10月8日 09:00\n你好"
            .write(to: file, atomically: true, encoding: .utf8)
        let link = folder.appendingPathComponent("link.txt")
        try FileManager.default.createSymbolicLink(at: link, withDestinationURL: file)
        let unsupported = folder.appendingPathComponent("other.html")
        try Data().write(to: unsupported)
        precondition(ChatFile.accepts(file))
        for invalid in [home, folder, link, unsupported, folder.appendingPathComponent("missing.zip"),
                        URL(string: "file://remote.invalid/chat.zip")!] {
            precondition(!ChatFile.accepts(invalid))
        }

        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        let drag = NSPasteboard.withUniqueName()
        defer { drag.releaseGlobally() }
        precondition(drag.writeObjects([file as NSURL]))
        let dropped = ChatFile.dragged(from: drag)
        precondition(dropped?.map(\.path) == [file.path])
        drag.clearContents()
        precondition(drag.writeObjects([unsupported as NSURL]))
        precondition(ChatFile.dragged(from: drag) == nil)
        var launched = [URL]()
        let pane = ArchiveWindow(routes: routes) { launched.append($0) }
        pane.installMenus(browser: NSMenuItem(), quit: NSMenuItem())
        precondition(!pane.view.configuration.websiteDataStore.isPersistent)
        precondition(!pane.window.isReleasedWhenClosed)
        pane.zoomIn()
        precondition(pane.view.pageZoom > 1)
        pane.resetZoom()

        func awaitCondition(_ description: String, _ done: () -> Bool) {
            let deadline = Date().addingTimeInterval(10)
            while !done() {
                if Date() > deadline {
                    fputs("Timeout: \(description), opened \(launched), page \(String(describing: pane.view.url))\n", stderr)
                    exit(1)
                }
                RunLoop.main.run(until: Date().addingTimeInterval(0.05))
            }
        }

        func waitForElement(_ selector: String) {
            var ready = false
            var pending = false
            awaitCondition(selector) {
                if !pending && !ready {
                    pending = true
                    pane.view.evaluateJavaScript("!!document.querySelector('\(selector)')?.getClientRects().length") { result, _ in
                        ready = result as? Bool == true
                        pending = false
                    }
                }
                return ready
            }
        }

        awaitCondition("initial load") { pane.view.title?.contains("ChatArchive") == true && !pane.view.isLoading }
        precondition(pane.view.url == home)
        waitForElement("dialog#onboarding[open]")
        let scenario = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : "demo"
        if scenario == "WeChat" || scenario == "QQ" {
            // Only the OS chat reader is simulated. Use the same controls,
            // HTTP service, report writer and WebKit handoff as the app.
            func click(_ selector: String) {
                waitForElement(selector)
                pane.view.evaluateJavaScript("document.querySelector('\(selector)').click()")
            }
            let group = scenario == "QQ"
            click(group ? "#tour-export" : "#tour-wechat")
            click(group ? "#sessions-items button.session-current:first-child:enabled" : "#sessions-items button:first-child:enabled")
            waitForElement("#sessions-start:disabled")
            if group {
                click("#sessions-group:enabled")
            } else {
                waitForElement("#sessions-self:enabled")
                pane.view.evaluateJavaScript("""
                    const selfMenu = document.getElementById('sessions-self');
                    selfMenu.value = '0';
                    selfMenu.dispatchEvent(new Event('change', {bubbles:true}));
                    """)
            }
            // Earlier rows reorder the participant menu. Review through real
            // WebKit, then undo in the group scenario without a native read.
            click("#sessions-more summary")
            click("#sessions-extend:enabled")
            waitForElement("#sessions-undo:enabled")
            if group {
                click("#sessions-undo:enabled")
            }
            click("#sessions-start:enabled")
            click("#flow-open:enabled")
            awaitCondition("selected report handoff") { !launched.isEmpty }
            let prefix = home.absoluteString + "#open-history-"
            precondition(launched.count == 1 && launched[0].absoluteString.hasPrefix(prefix))
            precondition(launched[0].absoluteString.count > prefix.count)
            print("PASS: macOS WebKit, synthetic \(scenario), screen revision, confirmed identity, offline report, history handoff")
            return
        }
        for _ in 0..<2 {
            waitForElement("#onboarding[open] #tour-next:enabled")
            pane.view.evaluateJavaScript("document.getElementById('tour-next').click()")
        }
        waitForElement("#onboarding[open] #tour-demo:enabled")
        let analysis = URL(string: "#analysis", relativeTo: home)!.absoluteURL
        pane.view.evaluateJavaScript("document.getElementById('tour-demo').click()")
        waitForElement("#analysis-open-report:enabled:not([hidden])")
        awaitCondition("analysis navigation") { pane.view.url == analysis }
        let targets = [
            ("/analysis/report.html", home.absoluteString + "#open-report"),
            ("/archive/index.html", home.absoluteString + "#open-archive"),
            ("/history/Abc9-_a/report.html", home.absoluteString + "#open-history-Abc9-_a"),
            (docs, docs)
        ]
        for (index, pair) in targets.enumerated() {
            if index == 0 {
                pane.view.evaluateJavaScript("document.getElementById('analysis-open-report').click()")
            } else {
                pane.view.evaluateJavaScript("void window.open('\(pair.0)', '_blank', 'noopener')")
            }
            awaitCondition(pair.0) { launched.count >= index + 1 }
            precondition(launched[index].absoluteString == pair.1)
        }
        pane.view.evaluateJavaScript("location.href = '/api/state'")
        RunLoop.main.run(until: Date().addingTimeInterval(0.25))
        precondition(pane.view.url == analysis && launched.count == targets.count)
        pane.receiveFiles(dropped!)
        waitForElement("#wechat-identities:not([hidden])")
        var received: String?
        let verify = """
            if (!window.chatArchiveDesktop) return "missing desktop marker";
            if (document.getElementById('wechat-private').checked ||
                document.querySelector('input[name=wechat-self]:checked')) return "unexpected confirmation";
            if (document.getElementById('wechat-name-1').textContent !== '小甲') return "missing nickname";
            return document.getElementById('source').value;
            """
        pane.view.callAsyncJavaScript(verify, arguments: [:], in: nil, in: .page) { result in
            if case .success(let value) = result { received = value as? String }
            else { received = "script failed" }
        }
        awaitCondition("native file handoff without automatic confirmation") { received != nil }
        // Python resolves /var to /private/var on macOS. Compare the files,
        // allowing only this kind of symlink normalization in parent folders.
        guard let path = received, path.hasPrefix("/"),
              URL(fileURLWithPath: path).resolvingSymlinksInPath() == file.resolvingSymlinksInPath()
        else { fputs("Handoff: synthetic input or identity state did not match\n", stderr); exit(1) }
        print("PASS: macOS WebKit, first-run onboarding, synthetic offline report, local file handoff, ephemeral session, zoom, browser destinations, restricted navigation")
    }
}
