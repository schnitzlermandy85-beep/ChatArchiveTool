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
    var reads = [Bool]()
    var selections = 0
    var onSelect: ((ChatElement?) -> Bool)?
    var onRead: (() -> Void)?

    init(_ role: String, _ id: String = "", _ value: String = "", _ nodes: [Node] = []) {
        self.role = role
        self.identifier = id
        self.value = value
        self.nodes = nodes
    }

    func children(visibleOnly: Bool) -> [ChatElement] {
        reads.append(visibleOnly)
        onRead?()
        return nodes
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
    static func main() throws {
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
        let pane = Node("AXTable", "chat_message_list")
        let window = Node("AXWindow", "", "", [list, header, pane, editor])
        func snapshot() throws -> SessionWindow { try SessionWindow(context: "client/123", window: window) }
        let first = try snapshot()
        precondition(first.entries.map(\.name) == ["测试对话", "测试群聊"])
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
        precondition(pane.reads.isEmpty && target.selections == 2)
        target.onSelect = { container in
            precondition(container === list)
            target.selected = true
            title.value = "测试对话"
            return true
        }

        let duplicate = message("甲", "10:01", "不能确认发言人")
        duplicate.nodes.append(Node("AXStaticText", "sender", "乙"))
        let quoted = message("乙", "下午 3:04:05", "多行\n正常内容", "incoming_message")
        quoted.nodes.append(Node("AXGroup", "quote_message", "", [duplicate]))
        pane.nodes = [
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
        precondition(target.selections == 3 && pane.reads == [true])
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
        list.nodes.append(Node("AXStaticText", "session_item_测试对话"))
        try expect(.stale) { _ = try SessionWindow.read(id, snapshot: snapshot, pause: {}) }
        precondition(button.selections == 0 && editor.reads.isEmpty && group.selections == 0 && target.selections == 3)
        print("mac-sessions: synthetic tree tests passed")
    }
}
