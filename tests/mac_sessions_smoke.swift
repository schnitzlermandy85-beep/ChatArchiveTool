// Compile only with mac_sessions_core.swift. No AX symbols, permission checks,
// or access to running applications are present in this synthetic test.
import Foundation

private final class Node: ChatElement {
    let role: String
    let identifier: String
    var title = ""
    var label = ""
    var value: String
    var selected: Bool?
    var nodes: [Node]
    var backing = NSObject()
    var reads = [Bool]()
    var selections = 0
    var onSelect: ((ChatElement?) -> Bool)?
    var onRead: (() throws -> Void)?

    init(_ role: String, _ id: String = "", _ value: String = "", _ nodes: [Node] = []) {
        self.role = role
        self.identifier = id
        self.value = value
        self.nodes = nodes
    }

    func children(visibleOnly: Bool) throws -> [ChatElement] {
        reads.append(visibleOnly)
        try onRead?()
        return nodes
    }

    func sameElement(as other: ChatElement) -> Bool {
        guard let other = other as? Node else { return false }
        return backing === other.backing
    }

    func select(name: String, in container: ChatElement?) -> Bool {
        precondition((try? sessionName()) == name)
        selections += 1
        return onSelect?(container) ?? false
    }
}

private func message(_ sender: String, _ time: String, _ content: String, _ id: String = "virtual_cell") -> Node {
    Node("AXRow", id, "", [
        Node("AXStaticText", "sender_name", sender),
        Node("AXStaticText", "message_time", time),
        Node("AXStaticText", "chat_bubble_item_view", content)
    ])
}

private func expect(_ code: SessionFailure, _ operation: () throws -> Void) throws {
    do {
        try operation()
        fatalError("Accepted invalid input: \(code)")
    } catch let error as SessionFailure {
        precondition(error == code, "Expected \(code), got \(error)")
    }
}

@main
private enum Tests {
    static func currentSessionHint() throws {
        let other = Node("AXStaticText", "session_item_其他")
        let target = Node("AXStaticText", "session_item_当前")
        let hidden = Node("AXStaticText", "session_item_截断…")
        let list = Node("AXList", "session_list", "", [other, hidden, target])
        let label = Node("AXStaticText", "", "当前")
        let header = Node("AXGroup", "big_title_line_h_view", "", [label])
        let pane = Node("AXTable", "chat_message_list", "", [message("甲", "11:11", "不应读取")])
        let window = Node("AXWindow", "", "", [list, header, pane])
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "synthetic", window: window) }
        let id = try snapshot().entries[1].id
        func check(_ expected: String?, verify: () throws -> Void = {}) throws {
            let active = try snapshot()
            let result = active.listResult(verifyWindow: verify)
            precondition(result["ok"] as? Bool == true && result["omittedNames"] as? Int == active.omittedNames)
            precondition((result["sessions"] as! NSArray).isEqual(to: active.entries.map(\.summary)))
            precondition(result["currentId"] as? String == expected)
            precondition(pane.reads.isEmpty && list.nodes.allSatisfy { $0.selections == 0 })
        }
        try check(id) // No explicit selection information, but one matching title.
        precondition(header.reads == [false] && id.count == 64)
        target.selected = true
        try check(id)
        try check(nil) { throw SessionFailure.ambiguous_window }
        try check(nil) { throw SessionFailure.stale }
        header.onRead = { throw SessionFailure.unavailable }
        try check(nil)
        header.onRead = nil
        other.selected = true
        try check(nil)
        other.selected = false
        hidden.selected = true
        try check(nil)
        hidden.selected = false
        target.selected = false
        try check(nil)
        target.selected = true
        list.nodes.append(Node("AXStaticText", "session_item_当前"))
        try check(nil)
        list.nodes.removeLast()
        header.nodes.append(Node("AXStaticText", "", "附加信息"))
        try check(nil)
        let direct = Node("AXStaticText", "chat_title", "不在列表中")
        window.nodes = [list, direct, pane]
        try check(nil)
        direct.value = "当前"
        try check(id)
        window.nodes = [list, direct]
        try check(nil)
        window.nodes = [list, direct, pane, Node("AXTable", "message_list")]
        try check(nil)
        window.nodes = [list, direct, header, pane]
        try check(nil)
    }

    static func manualContinuation() throws {
        let target = Node("AXStaticText", "session_item_原会话")
        target.label = "群聊"
        target.selected = true
        let other = Node("AXStaticText", "session_item_其他人")
        let list = Node("AXList", "session_list", "", [target, other])
        let header = Node("AXStaticText", "chat_title", "原会话")
        let visible = message("甲", "2026-01-01 10:00", "用户上翻后的文字")
        let foreign = message("乙", "2026-01-01 10:01", "不能读取")
        let pane = Node("AXTable", "chat_message_list", "", [visible])
        let window = Node("AXWindow", "", "", [list, header, pane])
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "app/42/window", window: window) }
        let id = try snapshot().entries[0].id
        let command = try SessionCommand(arguments: ["extend", "QQ", id])
        precondition(command == .extend)
        for args in [[], ["extend"], ["extend", "QQ"], ["extend", "QQ", id, "extra"],
                     ["extend", "QQ", String(repeating: "G", count: 64)], ["read", "WeChat", "short"],
                     ["status", "WeChat", id], ["scroll", "QQ", id]] {
            try expect(.invalid) { _ = try SessionCommand(arguments: args) }
        }
        let result = try SessionWindow.extend(id, snapshot: snapshot)
        precondition(pane.reads == [true, true] && visible.reads == [false, false])
        let opened = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        precondition((result as NSDictionary).isEqual(to: opened))
        precondition(result["isGroup"] as? Bool == true && result["scope"] as? String == "visible")
        pane.reads.removeAll()

        // A different open chat, a changed context or a duplicate title must
        // be rejected without touching the pane or activating the original.
        pane.nodes = [foreign]
        header.value = "其他人"
        target.selected = false
        other.selected = true
        try expect(.unverified) { _ = try SessionWindow.extend(id, snapshot: snapshot) }
        header.value = "原会话"
        target.selected = nil
        try expect(.unverified) { _ = try SessionWindow.extend(id, snapshot: snapshot) }
        other.selected = false
        try expect(.stale) {
            _ = try SessionWindow.extend(id, snapshot: { try SessionWindow(context: "app/42/new", window: window) })
        }
        list.nodes.append(Node("AXStaticText", "session_item_原会话"))
        try expect(.stale) { _ = try SessionWindow.extend(id, snapshot: snapshot) }
        list.nodes.removeLast()
        precondition(pane.reads.isEmpty && foreign.reads.isEmpty)

        // The title may change while enumerating visible row references.
        // Never inspect the newly active conversation's row fields.
        pane.onRead = { header.value = "其他人" }
        try expect(.unverified) { _ = try SessionWindow.extend(id, snapshot: snapshot) }
        precondition(foreign.reads.isEmpty)
        header.value = "原会话"
        let replacement = Node("AXTable", "chat_message_list", "", [foreign])
        pane.onRead = { window.nodes[2] = replacement }
        try expect(.unverified) { _ = try SessionWindow.extend(id, snapshot: snapshot) }
        precondition(foreign.reads.isEmpty && replacement.reads.isEmpty)
        window.nodes[2] = pane
        pane.nodes = [visible]
        pane.reads.removeAll()
        pane.onRead = {
            if pane.reads.count == 2 { pane.nodes = [message("甲", "2026-01-01 10:00", "滚动尚未停止")] }
        }
        try expect(.unverified) { _ = try SessionWindow.extend(id, snapshot: snapshot) }
        pane.onRead = nil
        pane.nodes = [visible]
        let stable = try SessionWindow.extend(id, snapshot: snapshot)
        precondition((stable as NSDictionary).isEqual(to: result))
        precondition([target, other, list, pane, window].allSatisfy { $0.selections == 0 })
    }

    static func filteredSelectionAndNames() throws {
        let name = Node("AXStaticText", "session_name", "目标")
        let target = Node("AXRow", "", "", [name, Node("AXStaticText", "message_text", "私密预览")])
        target.title = "禁止作为会话名的预览\n目标"
        let duplicate = Node("AXStaticText", "session_item_同名")
        let truncated = Node("AXStaticText", "session_item_其他人…")
        let conflicted = Node("AXRow", "session_item_甲", "", [Node("AXStaticText", "session_name", "乙")])
        let ambiguous = Node("AXRow", "", "", [Node("AXStaticText", "chat_name", "丙"),
                                              Node("AXStaticText", "会话名称", "丁")])
        ambiguous.title = "也不能用标题代替"
        let list = Node("AXList", "session_list", "", [
            target, duplicate, Node("AXStaticText", "session_item_同名"), truncated, conflicted, ambiguous
        ])
        let row = message("甲", "2026-06-09 09:00", "已核对正文")
        let window = Node("AXWindow", "", "", [
            list, Node("AXStaticText", "chat_title", "目标"), Node("AXTable", "chat_message_list", "", [row])
        ])
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "synthetic", window: window) }
        let initial = try snapshot()
        precondition(initial.entries.map(\.name) == ["目标"])
        precondition(initial.omittedNames == 5)
        let id = initial.entries[0].id
        for rejected in [duplicate, truncated, conflicted, ambiguous] {
            rejected.selected = true
            try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
            precondition(row.reads.isEmpty)
            rejected.selected = false
        }
        let stable = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        precondition(stable["name"] as? String == "目标" && row.reads == [false, false])
        name.value = "新目标"
        try expect(.stale) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }

        // A selected wrapper containing the actual session item is not a
        // second, conflicting conversation.
        let wrapped = Node("AXStaticText", "session_item_目标")
        let wrapper = Node("AXRow", "", "", [wrapped])
        wrapper.selected = true
        list.nodes = [wrapper]
        let wrappedID = try snapshot().entries[0].id
        let result = try SessionWindow.read(wrappedID, snapshot: snapshot, pause: {})
        precondition(result["name"] as? String == "目标" && wrapped.selections == 0)
    }

    static func labelledPreviewsAndSeparators() throws {
        let target = Node("AXStaticText", "session_item_已打开")
        let pane = Node("AXTable", "chat_message_list")
        let window = Node("AXWindow", "", "", [
            Node("AXList", "session_list", "", [target]), Node("AXStaticText", "chat_title", "已打开"), pane
        ])
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "synthetic", window: window) }
        let id = try snapshot().entries[0].id
        let previews = ["引用", "forward_preview", "轉發預覽"].enumerated().map { index, label in
            let wrapper = Node("AXGroup", index == 2 ? "generated_17" : "", "",
                               [message("外部发言人", "2024-02-29 12:00", "被引内容")])
            wrapper.label = label
            return wrapper
        }
        let actual = message("甲", "10:01", "自己的发言")
        actual.nodes += previews
        let nextDay = Node("AXStaticText", "generated_42", "2026-02-01")
        nextDay.label = "日期分隔"
        let conflict = Node("AXStaticText", "message_text", "2026-02-02")
        conflict.label = "日期分隔"
        let missingYear = Node("AXStaticText", "generated_43", "2月3日")
        missingYear.label = "時間分隔"
        pane.nodes = [Node("AXStaticText", "date_separator", "2026-01-31"), actual] + previews + [
            nextDay, message("乙", "10:02", "跨日"),
            conflict, message("甲", "10:03", "不能从正文确定日期"),
            nextDay, missingYear, message("乙", "10:04", "不能沿用已失效日期")
        ]
        let result = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        let rows = result["messages"] as! [[String: Any]]
        precondition(previews.allSatisfy { $0.reads.isEmpty })
        precondition(rows.map { $0["text"] as! String } == ["自己的发言", "跨日"])
        precondition((rows[0]["time"] as? String)?.hasPrefix("2026-01-31T10:01") == true)
        precondition((rows[1]["time"] as? String)?.hasPrefix("2026-02-01T10:02") == true)
        precondition(result["skipped"] as? Int == 6)
    }

    // Same two speakers and timestamps on both sides of a transition. Only
    // fresh, stable readable content can distinguish the two conversations.
    static func delayedPane() throws {
        let old = Node("AXRow", "session_item_A")
        let target = Node("AXRow", "session_item_B")
        let title = Node("AXStaticText", "chat_title", "A")
        let list = Node("AXList", "session_list", "", [old, target])
        let pane = Node("AXTable", "chat_message_list")
        let window = Node("AXWindow", "", "", [list, title, pane])
        func rows(_ label: String) -> [Node] {
            [message("甲", "2026-01-01 10:00", label + "1"),
             message("乙", "2026-01-01 10:01", label + "2")]
        }
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "synthetic", window: window) }
        func reset() {
            old.selected = true
            target.selected = false
            title.value = "A"
            pane.onRead = nil
            pane.nodes = rows("旧")
            pane.reads.removeAll()
        }
        func selectB() {
            old.selected = false
            target.selected = true
            title.value = "B"
        }
        reset()
        let id = try snapshot().entries[1].id
        let prior = pane.nodes
        // The header switches immediately but the old rows remain. Even the
        // partially retained case must be rejected before reading old fields.
        target.onSelect = { _ in selectB(); return true }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        precondition(prior.allSatisfy { $0.reads.isEmpty })
        reset()
        target.onSelect = { _ in
            selectB()
            let stale = pane.nodes[1]
            pane.nodes = rows("新")
            pane.nodes[1].backing = stale.backing // new wrapper around the same row
            return true
        }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        precondition(pane.nodes.allSatisfy { $0.reads.isEmpty })

        // Different wrappers and row handles, same title and selection. The
        // first pane read is still A, then the next snapshot publishes B.
        reset()
        var pendingReplacement = false
        target.onSelect = { _ in
            selectB()
            pane.nodes = rows("旧")
            pane.onRead = { pendingReplacement = true }
            return true
        }
        try expect(.unverified) {
            _ = try SessionWindow.read(id, snapshot: {
                if pendingReplacement {
                    pane.nodes = rows("新")
                    pane.onRead = nil
                    pendingReplacement = false
                }
                return try snapshot()
            }, pause: {})
        }
        precondition(pane.reads == [true, true, true])

        // Once opened by the user, a stable conversation with recycled rows
        // and no AXSelected information should work without another press.
        let presses = target.selections
        target.selected = nil
        old.selected = nil
        let result = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        let messages = result["messages"] as! [[String: Any]]
        precondition(messages.map { $0["text"] as! String } == ["新1", "新2"])
        precondition(target.selections == presses)

        // An initially opened conversation may be left and reopened by the
        // user. Do not wait for its header to recur over an unverified pane.
        var scans = 0
        try expect(.unverified) {
            _ = try SessionWindow.read(id, snapshot: {
                scans += 1
                title.value = scans == 2 ? "A" : "B"
                return try snapshot()
            }, pause: {})
        }
        precondition(scans == 2 && target.selections == presses)
        title.value = "B"

        // Selection becomes indeterminate or contradicts a still matching
        // title during either scan. Neither case can release the transcript.
        target.selected = true
        pane.onRead = { target.selected = nil }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        target.selected = true
        pane.reads.removeAll()
        pane.onRead = { if pane.reads.count == 2 { old.selected = true } }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        precondition(target.selections == presses)
        old.selected = false
        pane.reads.removeAll()
        pane.onRead = { if pane.reads.count == 2 { pane.nodes.append(message("乙", "", "未核实")) } }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        pane.onRead = nil
        target.onSelect = nil
    }

    static func visibleCollections() {
        var requests = [String]()
        var attributes: [String: NSArray] = [
            "AXVisibleRows": [], "AXVisibleChildren": ["visible"], "AXChildren": ["offscreen"],
        ]
        func read(_ name: String) -> NSArray? {
            requests.append(name)
            return attributes[name]
        }
        let children = childCollection(visibleOnly: true, read: read)
        precondition(children?.rows.firstObject as? String == "visible" && children?.clip == false)
        precondition(requests == ["AXVisibleRows", "AXVisibleChildren"])
        attributes.removeValue(forKey: "AXVisibleChildren")
        precondition(childCollection(visibleOnly: true, read: read)?.rows.count == 0)
        precondition(!requests.contains("AXChildren"))
        attributes.removeValue(forKey: "AXVisibleRows")
        precondition(childCollection(visibleOnly: true, read: read)?.clip == true)
        precondition(childCollection(visibleOnly: false, read: read)?.clip == false)
    }

    static func main() throws {
        try currentSessionHint()
        try manualContinuation()
        visibleCollections()
        try filteredSelectionAndNames()
        try labelledPreviewsAndSeparators()
        try delayedPane()
        let target = Node("AXStaticText", "session_item_测试对话")
        target.title = "测试对话\n最后一条预览"
        target.label = "私聊"
        target.selected = false
        let group = Node("AXRow")
        group.title = "测试群聊\n最新预览"
        group.label = "群聊"
        let button = Node("AXButton", "session_item_勿触发")
        let editor = Node("AXTextArea")
        let list = Node("AXList", "session_list", "", [
            target, group, button, Node("AXStaticText", "session_item_同名"),
            Node("AXStaticText", "session_item_同名"), Node("AXStaticText", "session_item_截断…")
        ])
        let title = Node("AXStaticText", "", "旧会话")
        let header = Node("AXGroup", "big_title_line_h_view", "", [title])
        let previousMessage = message("不应读取", "2026-01-01 10:00", "非目标会话")
        let pane = Node("AXTable", "chat_message_list", "", [previousMessage])
        let window = Node("AXWindow", "", "", [list, header, pane, editor])
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "client/123", window: window) }
        let first = try snapshot()
        precondition(first.entries.map(\.name) == ["测试对话", "测试群聊"])
        precondition(first.omittedNames == 3) // both duplicates and one truncated title
        let id = first.entries[0].id
        let summaries = first.entries.map(\.summary)
        let json = try JSONSerialization.data(withJSONObject: summaries)
        precondition(!String(decoding: json, as: UTF8.self).contains("预览"))
        precondition(summaries[0]["isGroup"] as? Bool == false && summaries[1]["isGroup"] as? Bool == true)
        precondition(id.utf8.count == 64 && id.allSatisfy { "0123456789abcdef".contains($0) })
        precondition(list.reads == [true] && pane.reads.isEmpty && editor.reads.isEmpty)
        try expect(.stale) {
            _ = try SessionWindow.read(id, snapshot: { try SessionWindow(context: "client/124", window: window) }, pause: {})
        }
        precondition(target.selections == 0)
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        target.onSelect = { _ in true }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        precondition(pane.reads == [true, true] && previousMessage.reads.isEmpty && target.selections == 2)
        pane.reads.removeAll()

        let duplicate = message("甲", "10:01", "不能确认发言人")
        duplicate.nodes.append(Node("AXStaticText", "sender", "乙"))
        let quoted = message("乙", "下午 3:04:05", "多行\n正常内容", "incoming_message")
        quoted.nodes.append(Node("AXGroup", "quote_message", "", [duplicate]))
        let selectedRows = [
            message("甲", "10:10", "无日期"),
            Node("AXStaticText", "date_separator", "2024年2月29日"),
            message("甲", "09:11", "第一条", "outgoing_message"), duplicate, quoted,
            message("甲", "", "缺时间"), message("甲", "22:01", "[图片]"),
            Node("AXStaticText", "date_separator", "2025-02-29"),
            message("甲", "10:10", "无效日期"),
            Node("AXStaticText", "date_separator", "2月10日"),
            message("甲", "09:10", "缺年份"),
            Node("AXStaticText", "time_separator", "2026/08/01 13:01"),
            message("甲", "", "不能沿用分隔条时间"),
            message("我", "15:02", "实名无法核验"),
            message("乙", "2026-08-01 15:03:41", "显式时间"),
            message("甲", "25:00", "错误时间"),
            Node("AXStaticText", "message_text", "甲 2026-08-01 16:30 不能从正文提取身份")
        ]
        target.onSelect = { container in
            precondition(container === list)
            target.selected = true
            title.value = "测试对话"
            pane.nodes = selectedRows
            return true
        }
        let result = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        guard let rows = result["messages"] as? [[String: Any]] else { fatalError("no output") }
        precondition(rows.count == 4 && result["skipped"] as? Int == 9)
        precondition(result["name"] as? String == "测试对话" && result["scope"] as? String == "visible")
        precondition(result["isGroup"] as? Bool == false)
        precondition((rows[0]["time"] as? String)?.hasPrefix("2024-02-29T09:11:00") == true)
        precondition((rows[1]["time"] as? String)?.hasPrefix("2024-02-29T15:04:05") == true)
        precondition((rows[2]["time"] as? String)?.hasPrefix("2026-08-01T15:02:00") == true)
        precondition(rows[0]["isSelf"] as? Bool == true && rows[1]["isSelf"] as? Bool == false)
        precondition(rows[2]["isSelf"] == nil && rows[1]["text"] as? String == "多行\n正常内容")
        precondition(rows[0]["timePrecision"] as? String == "minute" && rows[1]["timePrecision"] as? String == "second")
        precondition((rows[3]["timestamp"] as! Int) - (rows[2]["timestamp"] as! Int) == 101)
        precondition(target.selections == 3 && pane.reads == [true, true, true] && previousMessage.reads.isEmpty)
        pane.onRead = { title.value = "切换其他会话" }
        try expect(.unverified) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        title.value = "测试对话"
        pane.onRead = nil
        pane.nodes = [message("甲", "11:11", "没有完整日期")]
        try expect(.no_messages) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        pane.nodes = [Node("AXStaticText", "date_separator", "2026-12-01"),
                      message("甲", "2026-12-02 00:01", "[图片]"),
                      message("乙", "00:02", "不可沿用过期分隔条日期")]
        try expect(.no_messages) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }

        let clocks = [
            ("上午9：15", "09:15:00", "minute"),
            ("下午 12:01", "12:01:00", "minute"),
            ("9:15 AM", "09:15:00", "minute"),
            ("9:15 pm", "21:15:00", "minute"),
            ("12:03:44 aM", "00:03:44", "second"),
            ("12：03：04\u{202F}PM", "12:03:04", "second"),
            ("09:05下午", "21:05:00", "minute"),
            ("pm 1:05:00", "13:05:00", "second"),
            ("2024 年 2 月 29 日 上午 10:11", "10:11:00", "minute"),
            ("2024年2月29日下午3：00", "15:00:00", "minute"),
            ("2024 / 2 / 29 9:15 PM", "21:15:00", "minute"),
            ("2024-02-29T19:40:15", "19:40:15", "second"),
            ("2024-02-29T19:41", "19:41:00", "minute")
        ]
        pane.nodes = [Node("AXStaticText", "日期分隔", "2024 年 2 月 29 日")]
        pane.nodes += clocks.map { message("甲", $0.0, "日期不从正文提取") }
        pane.nodes += [Node("AXStaticText", "時間分隔", "2025 - 04 - 02 9:00 PM"),
                       Node("AXRow", "", "", [Node("AXStaticText", "發送者", "乙"),
                                              Node("AXStaticText", "發送時間", "上午12：05"),
                                              Node("AXStaticText", "訊息內容", "2026-07-01 11:02")])]
        let localized = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        let parsed = localized["messages"] as! [[String: Any]]
        precondition(parsed.count == clocks.count + 1 && localized["skipped"] as? Int == 0)
        for (row, expected) in zip(parsed, clocks) {
            precondition((row["time"] as? String)?.hasPrefix("2024-02-29T" + expected.1) == true, expected.0)
            precondition(row["timePrecision"] as? String == expected.2, expected.0)
        }
        precondition((parsed.last?["time"] as? String)?.hasPrefix("2025-04-02T00:05:00") == true)
        precondition(parsed.last?["text"] as? String == "2026-07-01 11:02")

        // An unsupported timestamp must not silently leave an old day usable
        // for the next time-only row. Recovery requires a verified separator.
        let invalid = [
            "12月2日 09:05", "02/12 09:05 AM", "周三 09:05", "凌晨1:20", "中午12:00", "晚上 8:10",
            "AM 09:15 PM", "下午9:15 am", "am 9:15 AM", "12:00 AM PM", "0:15 am", "13:01 pm",
            "24:00", "15:60", "09:30:61", "2026-02-29 12:00", "2026/12-02 09:01", "2026年12/02 09:01",
            "2026-12-02T12:00 pm", "2026-12-02T25:61", "2026-12-02 09:35 其他信息",
            "收到 2026-12-02 09:35", "2026-12-02\n09:25"
        ]
        for raw in invalid {
            pane.nodes = [Node("AXStaticText", "date_separator", "2026-12-01"),
                          message("甲", raw, "错误时间"),
                          message("乙", "10:00", "不可沿用旧日期")]
            try expect(.no_messages) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        }
        let conflicting = message("甲", "11:01", "时间冲突")
        conflicting.nodes.append(Node("AXStaticText", "時間", "2026-12-02 11:01"))
        pane.nodes = [Node("AXStaticText", "date_separator", "2026-12-01"), conflicting,
                      message("甲", "11:02", "没有有效日期"),
                      message("甲", "2026-12-02T11:03", "本条有日期"),
                      message("甲", "11:04", "不能从上一消息继承"),
                      Node("AXStaticText", "date_separator", "2026-12-03T09:03:00"),
                      message("甲", "11:05", "新日期")]
        let recovered = try SessionWindow.read(id, snapshot: snapshot, pause: {})
        let verified = recovered["messages"] as! [[String: Any]]
        precondition(verified.count == 2 && recovered["skipped"] as? Int == 3)
        precondition((verified.last?["time"] as? String)?.hasPrefix("2026-12-03T11:05:00") == true)
        list.nodes.append(Node("AXStaticText", "session_item_未知"))
        let unsafe = try snapshot()
        precondition(unsafe.omittedNames == 4 && unsafe.entries.count == 2)
        list.nodes.append(Node("AXStaticText", "session_item_测试对话"))
        try expect(.stale) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        precondition(button.selections == 0 && editor.reads.isEmpty && group.selections == 0 && target.selections == 3)
        print("mac-sessions: synthetic tree tests passed")
    }
}
