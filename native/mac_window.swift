// The worker serves one trusted document. Neither help sites nor user-created
// archives should ever become the document running inside this application.
import AppKit
import WebKit
import UniformTypeIdentifiers

struct WindowRoutes {
    let home: URL

    enum Destination: Equatable {
        case window, browser(URL), blocked
    }

    init?(_ url: URL) {
        guard let port = url.port, (1...65535).contains(port),
              url.absoluteString == "http://127.0.0.1:\(port)/" else { return nil }
        home = url
    }

    func isWorkspace(_ url: URL?) -> Bool {
        guard let url = url else { return false }
        if url == home { return true }
        // The workspace uses pushState for its four views. Keep the allowlist
        // exact, including the port, when checking file panels and new windows.
        return ["export", "screenshots", "analysis", "help", "page-title"].contains {
            url.absoluteString == home.absoluteString + "#" + $0
        }
    }

    func destination(_ url: URL) -> Destination {
        if isWorkspace(url) { return .window }
        // The default browser has a separate cookie jar. Bootstrap the usual
        // HttpOnly session on / before navigating to the authenticated file.
        // Never put a token, local path or arbitrary redirect in an external URL.
        switch url.absoluteString {
        case home.absoluteString + "analysis/report.html":
            return .browser(home.appendingFragment("open-report"))
        case home.absoluteString + "archive/index.html":
            return .browser(home.appendingFragment("open-archive"))
        case "https://mac.weixin.qq.com/",
             "https://shuakami.github.io/qq-chat-exporter/docs/macos-deploy.html",
             "https://consumer.huawei.com/cn/support/content/zh-cn01118496/",
             "https://support.apple.com/zh-cn/102445":
            return .browser(url)
        default:
            return .blocked
        }
    }
}

private extension URL {
    func appendingFragment(_ value: String) -> URL {
        // Caller supplies only the validated loopback root and fixed fragments.
        return URL(string: "#" + value, relativeTo: self)!.absoluteURL
    }
}

@MainActor
final class ArchiveWindow: NSObject, WKNavigationDelegate, WKUIDelegate {
    let routes: WindowRoutes
    let window: NSWindow
    let view: WKWebView
    private let openBrowser: (URL) -> Void
    private var needsReload = false

    init(routes: WindowRoutes, openBrowser: @escaping (URL) -> Void) {
        self.routes = routes
        self.openBrowser = openBrowser
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        view = WKWebView(frame: .zero, configuration: configuration)
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1200, height: 800)
        let width = min(screen.width - 24, 1280)
        let height = min(screen.height - 64, 860)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        super.init()
        window.title = "聊天档案"
        window.isReleasedWhenClosed = false
        window.contentMinSize = NSSize(width: min(width, 400), height: min(height, 420))
        window.center()
        window.setFrameAutosaveName("ChatArchiveWorkspace")
        window.contentView = view
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsMagnification = true
        view.load(URLRequest(url: routes.home))
    }

    func show() {
        NSApp.activate(ignoringOtherApps: true)
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        if needsReload { retry() }
    }

    @objc func zoomIn() { view.pageZoom = min(2, view.pageZoom + 0.1) }
    @objc func zoomOut() { view.pageZoom = max(0.75, view.pageZoom - 0.1) }
    @objc func resetZoom() { view.pageZoom = 1; view.magnification = 1 }

    private func retry() {
        needsReload = false
        view.load(URLRequest(url: routes.home))
    }

    private func loadFailed(_ error: Error? = nil) {
        if (error as NSError?)?.code == NSURLErrorCancelled || needsReload { return }
        needsReload = true
        guard window.isVisible else { return }
        let alert = NSAlert()
        alert.messageText = "应用窗口未能加载"
        alert.informativeText = "可以重新加载，或用默认浏览器打开同一个本地工作区。后台任务会继续运行。"
        alert.addButton(withTitle: "重新加载")
        alert.addButton(withTitle: "用浏览器打开")
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self = self else { return }
            if response == .alertFirstButtonReturn { self.retry() }
            else { self.openBrowser(self.routes.home) }
        }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { loadFailed() }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadFailed(error)
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadFailed(error)
    }

    private func route(_ action: WKNavigationAction) -> Bool {
        guard action.request.httpMethod == "GET", let url = action.request.url else { return false }
        switch routes.destination(url) {
        case .window:
            return action.targetFrame?.isMainFrame == true
        case .browser(let destination):
            if action.sourceFrame.isMainFrame && routes.isWorkspace(action.sourceFrame.request.url) &&
                (action.targetFrame == nil || action.navigationType == .linkActivated) {
                openBrowser(destination)
            }
            return false
        case .blocked:
            return false
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(route(action) ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        // Some WebKit versions deliver target=_blank directly to the UI delegate.
        _ = route(action)
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "好")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "继续")
        alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        // Only screenshot import uses a file input. Folder and archive paths
        // use the existing picker in the backend and never cross a JS bridge.
        guard frame.isMainFrame, routes.isWorkspace(frame.request.url) else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.title = "选择聊天截图"
        panel.canChooseDirectories = false
        panel.allowedContentTypes = [.png, .jpeg]
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func installMenus(browser: NSMenuItem, quit: NSMenuItem) {
        let bar = NSMenu()
        func submenu(_ title: String) -> NSMenu {
            let menu = NSMenu(title: title)
            bar.addItem(withTitle: title, action: nil, keyEquivalent: "").submenu = menu
            return menu
        }
        let app = submenu("聊天档案")
        app.addItem(withTitle: "隐藏聊天档案", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(.separator())
        app.addItem(quit)
        let edit = submenu("编辑")
        // Use the responder chain so WebKit retains native IME and editing behavior.
        for (title, selector, key) in [("撤销", "undo:", "z"), ("重做", "redo:", "Z"),
                                       ("剪切", "cut:", "x"), ("复制", "copy:", "c"),
                                       ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")] {
            edit.addItem(withTitle: title, action: Selector(selector), keyEquivalent: key)
        }
        let display = submenu("显示")
        for (title, selector, key) in [("放大", #selector(zoomIn), "="), ("缩小", #selector(zoomOut), "-"),
                                       ("实际大小", #selector(resetZoom), "0")] {
            display.addItem(withTitle: title, action: selector, keyEquivalent: key).target = self
        }
        display.addItem(.separator())
        display.addItem(browser)
        let windows = submenu("窗口")
        windows.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.windowsMenu = windows
        NSApp.mainMenu = bar
    }
}
