// Compiled separately by scripts/smoke_mac_window.py. No documents or services
// belonging to the user are loaded. Browser handoffs are captured in memory.
import AppKit
import WebKit

@main
struct WindowSmoke {
    @MainActor
    static func main() {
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
                        home.absoluteString + "analysis/report.html?token=test", home.absoluteString + "archive/image.jpg"] {
            precondition(routes.destination(URL(string: blocked)!) == .blocked)
        }

        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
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
        print("PASS: macOS WebKit, first-run onboarding, synthetic offline report, ephemeral session, zoom, browser destinations, restricted navigation")
    }
}
