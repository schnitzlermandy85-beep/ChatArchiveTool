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
        // Compare the literal address: no other origin, path components,
        // percent escapes, queries or fragments can enter the handoff.
        let prefix = home.absoluteString + "history/", suffix = "/report.html"
        let address = url.absoluteString
        if address.hasPrefix(prefix), address.hasSuffix(suffix) {
            let id = address.dropFirst(prefix.count).dropLast(suffix.count)
            if (1...100).contains(id.utf8.count),
               id.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "_" || $0 == "-") }) {
                return .browser(home.appendingFragment("open-history-" + id))
            }
            return .blocked
        }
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

enum ChatFile {
    static let extensions: Set<String> = ["zip", "txt", "json", "jsonl"]

    // Only inspect metadata after the user drops or opens the file. No
    // bookmark, pasteboard polling, database access or automatic export.
    static func accepts(_ url: URL) -> Bool {
        guard url.isFileURL, ["", "localhost"].contains(url.host ?? ""),
              url.user == nil, url.password == nil, url.port == nil,
              url.query == nil, url.fragment == nil, url.path.hasPrefix("/"),
              !url.path.hasPrefix("//"), url.path.rangeOfCharacter(from: .controlCharacters) == nil,
              extensions.contains(url.pathExtension.lowercased()),
              let info = try? url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey,
                                                            .isAliasFileKey, .isReadableKey, .volumeIsLocalKey])
        else { return false }
        return info.isRegularFile == true && info.isSymbolicLink != true &&
               info.isAliasFile != true && info.isReadable == true && info.volumeIsLocal == true
    }
    // Retain WebKit drag behavior for text and screenshot inputs. Never
    // dispatch the same chat file to both the native and HTML drop handlers.
    @MainActor
    static func dragged(from board: NSPasteboard) -> [URL]? {
        guard board.types?.contains(.fileURL) == true,
              let urls = board.readObjects(forClasses: [NSURL.self],
                                           options: [.urlReadingFileURLsOnly: true]) as? [URL],
              urls.contains(where: { ChatFile.extensions.contains($0.pathExtension.lowercased()) })
        else { return nil }
        return urls
    }
}

@MainActor
private final class ChatWebView: WKWebView {
    var receive: (([URL]) -> Void)?
    private var previousTitle: String?

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        if let urls = ChatFile.dragged(from: sender.draggingPasteboard) {
            previousTitle = window?.title
            window?.title = urls.count == 1 ? "松开以选择聊天文件" : "请一次拖入一个文件"
            return .copy
        }
        return super.draggingEntered(sender)
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        if previousTitle != nil { return .copy }
        return super.draggingUpdated(sender)
    }

    private func resetTitle() {
        if let previousTitle = previousTitle { window?.title = previousTitle }
        previousTitle = nil
    }

    override func draggingExited(_ sender: NSDraggingInfo?) {
        if previousTitle != nil { resetTitle() }
        else { super.draggingExited(sender) }
    }

    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool {
        previousTitle != nil || super.prepareForDragOperation(sender)
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        resetTitle()
        guard let urls = ChatFile.dragged(from: sender.draggingPasteboard) else {
            return super.performDragOperation(sender)
        }
        receive?(urls)
        return true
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
    private var pendingInput = false

    init(routes: WindowRoutes, openBrowser: @escaping (URL) -> Void) {
        self.routes = routes
        self.openBrowser = openBrowser
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuration.userContentController.addUserScript(WKUserScript(
            source: "window.chatArchiveDesktop = true;", injectionTime: .atDocumentStart,
            forMainFrameOnly: true))
        let browser = ChatWebView(frame: .zero, configuration: configuration)
        view = browser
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
        browser.registerForDraggedTypes([.fileURL])
        browser.receive = { [weak self] urls in self?.receiveFiles(urls) }
        view.load(URLRequest(url: routes.home))
    }

    func receiveFiles(_ urls: [URL]) {
        guard !pendingInput else { inputAlert("请先处理上一个文件，再选择新文件。"); return }
        guard urls.count == 1, let url = urls.first, ChatFile.accepts(url) else {
            inputAlert("请一次选择一个可读取的本机 ZIP、TXT、JSON 或 JSONL 文件。")
            return
        }
        pendingInput = true
        deliver(url, attempts: 100)
    }

    private func deliver(_ url: URL, attempts: Int) {
        // Finder can open a document before the worker and onboarding have
        // finished initializing. Only retry until the handler is installed.
        guard attempts > 0 else {
            pendingInput = false
            inputAlert("导入页尚未就绪。请在窗口加载后重新拖入文件。")
            return
        }
        func later() {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { [weak self] in
                self?.deliver(url, attempts: attempts - 1)
            }
        }
        guard !view.isLoading, routes.isWorkspace(view.url) else { later(); return }
        // The path is a structured argument, never JS source, a URL, or a log.
        let script = """
            if (typeof window.receiveChatFile !== 'function') return 'pending';
            await window.receiveChatFile(path);
            return 'handled';
            """
        view.callAsyncJavaScript(script, arguments: ["path": url.path], in: nil, in: .page) { [weak self] result in
            guard let self = self else { return }
            if case .success(let value) = result, value as? String == "pending" {
                later()
                return
            }
            self.pendingInput = false
            if case .failure = result { self.inputAlert("无法选择这个文件，请在导入页手动选择。") }
        }
    }

    private func inputAlert(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "未选择聊天文件"
        alert.informativeText = message
        alert.addButton(withTitle: "好")
        alert.beginSheetModal(for: window)
    }

    @objc private func chooseChatFile() {
        let panel = NSOpenPanel()
        panel.title = "打开聊天文件"
        panel.canChooseDirectories = false
        panel.allowedContentTypes = ChatFile.extensions.compactMap { UTType(filenameExtension: $0) }
        panel.beginSheetModal(for: window) { [weak self] response in
            if response == .OK { self?.receiveFiles(panel.urls) }
        }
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
        let files = submenu("文件")
        files.addItem(withTitle: "打开聊天文件…", action: #selector(chooseChatFile), keyEquivalent: "o").target = self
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
