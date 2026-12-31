// Native macOS share entry. Inspired by Dukou's documented NSItemProvider flow.
// No WeChat process access, password, network entitlement or app-group dependency.
import AppKit
import UniformTypeIdentifiers

@objc(ChatArchiveShareViewController)
final class ShareViewController: NSViewController {
    private let status = NSTextField(wrappingLabelWithString: "先把选中的对话存为 ZIP，保存后可以直接带到聊天档案的导入页。")
    private var saveButton: NSButton!
    private var cancelButton: NSButton!
    private var staged: URL?
    private var saved: URL?
    private var closed = false

    override func loadView() {
        view = NSView(frame: NSRect(x: 0, y: 0, width: 400, height: 190))
        let title = NSTextField(labelWithString: "导出微信聊天 ZIP")
        title.font = .boldSystemFont(ofSize: 18)
        saveButton = NSButton(title: "选择保存位置…", target: self, action: #selector(save))
        cancelButton = NSButton(title: "取消", target: self, action: #selector(cancelShare))
        let buttons = NSStackView(views: [saveButton, cancelButton])
        let stack = NSStackView(views: [title, status, buttons])
        stack.orientation = .vertical; stack.alignment = .leading; stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false; view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -24),
            stack.topAnchor.constraint(equalTo: view.topAnchor, constant: 24),
            status.widthAnchor.constraint(equalTo: stack.widthAnchor)
        ])
        preferredContentSize = view.frame.size
    }

    @objc private func save() {
        guard let context = extensionContext else { return }
        let providers = context.inputItems.compactMap { $0 as? NSExtensionItem }.flatMap { $0.attachments ?? [] }
        guard providers.count == 1, let provider = providers.first else {
            status.stringValue = "请选择一批合并转发的聊天记录。一次保存一个 ZIP。"; return
        }
        saveButton.isEnabled = false
        let types = provider.registeredTypeIdentifiers
        let zip = types.first { UTType($0)?.conforms(to: .zip) == true }
        // A provider can also advertise a plain-text label or thumbnail.
        // Prefer the actual file to such generic representations.
        if zip == nil && provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
            _ = provider.loadObject(ofClass: NSURL.self) { [weak self] object, error in
                guard let url = object as? URL, url.isFileURL, ["", "localhost"].contains(url.host ?? "")
                else { self?.stage(nil, error: error); return }
                let scoped = url.startAccessingSecurityScopedResource()
                defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                var coordinationError: NSError?
                NSFileCoordinator().coordinate(readingItemAt: url, options: .withoutChanges, error: &coordinationError) { readable in
                    self?.stage(readable, error: error)
                }
                if let coordinationError { self?.fail(coordinationError) }
            }
        } else if let type = zip ?? types.first(where: { UTType($0)?.conforms(to: .data) == true }) {
            provider.loadFileRepresentation(forTypeIdentifier: type) { [weak self] url, error in
                self?.stage(url, error: error)
            }
        } else {
            status.stringValue = "微信没有提供聊天 ZIP。请先多选消息，再选择合并转发到其他应用。"
            saveButton.isEnabled = true
        }
    }

    // The item provider's temporary file disappears when its callback returns.
    // Copy synchronously inside that callback; only our own copy crosses queues.
    private func stage(_ url: URL?, error: Error?) {
        do {
            if let error { throw error }
            guard let url, url.isFileURL, ["", "localhost"].contains(url.host ?? "") else {
                throw failure("微信没有返回本机文件，请重新多选并合并转发。")
            }
            let values = try url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey, .isSymbolicLinkKey, .volumeIsLocalKey])
            guard values.volumeIsLocal == true, values.isRegularFile == true, values.isSymbolicLink != true,
                  let size = values.fileSize, size > 0, size <= 1_073_741_824 else {
                throw failure("请使用不超过 1 GB 的非空本机 ZIP 文件。")
            }
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            guard try handle.read(upToCount: 4) == Data([0x50, 0x4b, 0x03, 0x04]) else {
                throw failure("收到的不是 ZIP。请多选聊天并合并转发，不要单独转发一条文字。")
            }
            let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
            let copy = directory.appendingPathComponent("微信聊天.zip")
            do {
                try FileManager.default.copyItem(at: url, to: copy)
                try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: copy.path)
            } catch {
                try? FileManager.default.removeItem(at: directory); throw error
            }
            DispatchQueue.main.async { [weak self] in
                guard let self, !self.closed else { try? FileManager.default.removeItem(at: directory); return }
                self.staged = copy; self.chooseDestination(copy)
            }
        } catch { fail(error) }
    }

    private func chooseDestination(_ copy: URL) {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.zip]
        let formatter = DateFormatter(); formatter.dateFormat = "yyyy-MM-dd-HHmmss"
        panel.nameFieldStringValue = "微信聊天-\(formatter.string(from: Date())).zip"
        panel.title = "保存选中的微信聊天"
        panel.message = "请选择本机文件夹。保存后可在聊天档案中打开，确认后再导入。"
        panel.begin { [weak self] response in
            guard let self else { return }
            defer { self.cleanup() }
            guard !self.closed, response == .OK, let destination = panel.url else {
                self.saveButton.isEnabled = true; return
            }
            do {
                // NSSavePanel authorizes only the user-selected destination.
                let data = try Data(contentsOf: copy, options: .mappedIfSafe)
                try data.write(to: destination, options: .atomic)
                try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: destination.path)
                self.saved = destination
                self.status.stringValue = "ZIP 已保存。打开后请核对文件和双方身份，确认后再导入。"
                self.saveButton.title = "在聊天档案中打开"
                self.saveButton.action = #selector(self.openSaved)
                self.saveButton.isEnabled = true
                self.cancelButton.title = "仅保存"
                self.cancelButton.action = #selector(self.finish)
            } catch { self.fail(error) }
        }
    }

    @objc private func openSaved() {
        // Open the document only in this extension's own containing app. No
        // URL scheme, shared directory or global default-handler change.
        let plugins = Bundle.main.bundleURL.deletingLastPathComponent()
        let contents = plugins.deletingLastPathComponent()
        let app = contents.deletingLastPathComponent()
        guard let file = saved, file.isFileURL, file.pathExtension.lowercased() == "zip",
              plugins.lastPathComponent == "PlugIns", contents.lastPathComponent == "Contents",
              app.pathExtension == "app", Bundle(url: app)?.bundleIdentifier == "com.chatarchivetool.desktop"
        else { handoffUnavailable(); return }
        saveButton.isEnabled = false
        cancelButton.isEnabled = false
        let options = NSWorkspace.OpenConfiguration()
        options.addsToRecentItems = false
        options.allowsRunningApplicationSubstitution = false
        NSWorkspace.shared.open([file], withApplicationAt: app, configuration: options) { [weak self] running, error in
            DispatchQueue.main.async {
                guard let self, !self.closed else { return }
                if running != nil && error == nil { self.finish() }
                else { self.handoffUnavailable() }
            }
        }
    }

    private func handoffUnavailable() {
        status.stringValue = "ZIP 已保存。未能打开应用，请把刚保存的 ZIP 从访达拖到聊天档案窗口。"
        saveButton.isEnabled = true
        cancelButton.isEnabled = true
        cancelButton.title = "完成"
    }

    private func failure(_ message: String) -> NSError {
        NSError(domain: "ChatArchiveShare", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
    }
    private func fail(_ error: Error) {
        DispatchQueue.main.async { [weak self] in
            self?.status.stringValue = "保存未完成：\(error.localizedDescription)"; self?.saveButton.isEnabled = true
        }
    }
    private func cleanup() {
        if let staged { try? FileManager.default.removeItem(at: staged.deletingLastPathComponent()) }
        staged = nil
    }
    @objc private func finish() { closed = true; cleanup(); extensionContext?.completeRequest(returningItems: nil) }
    @objc private func cancelShare() { closed = true; cleanup(); extensionContext?.cancelRequest(withError: NSError(domain: NSCocoaErrorDomain, code: NSUserCancelledError)) }
}
