// Semantic rules shared by the AX adapter and synthetic-tree tests. No dates,
// senders, or interaction direction are inferred from bubble position or order.
import Foundation
import CryptoKit

enum SessionFailure: String, Error {
    case invalid, permission, not_running, unavailable, stale, unverified, no_messages

    var help: String {
        switch self {
        case .invalid: return "请选择支持的客户端和当前列表中的会话。"
        case .permission: return "请在系统设置 → 隐私与安全性 → 辅助功能中允许系统列出的聊天档案应用，再重新打开应用。"
        case .not_running: return "请先打开客户端，登录后让会话列表显示在主窗口中。"
        case .unavailable: return "请展开客户端主窗口，显示最近会话并关闭弹窗。如果客户端没有提供可访问的列表，请改用文件或截图导入。"
        case .stale: return "会话列表已变化，或存在同名会话。请刷新列表并重新选择。"
        case .unverified: return "未能核对会话标题。请在客户端手动打开目标会话并保持窗口不变，然后重新读取。"
        case .no_messages: return "当前可见消息缺少可核对的时间、发送者或正文。请在客户端显示完整消息，或使用聊天导出文件和截图导入。"
        }
    }
}

// List access uses only visible rows. The adapter never traverses a message
// pane while finding session names, and never selects a child button.
protocol ChatElement: AnyObject {
    var role: String { get }
    var identifier: String { get }
    var title: String { get }
    var label: String { get }
    var value: String { get }
    var selected: Bool? { get }
    func children(visibleOnly: Bool) throws -> [ChatElement]
    func select(name: String, in container: ChatElement?) -> Bool
}

private extension String {
    var trimmed: String { trimmingCharacters(in: .whitespacesAndNewlines) }
    var key: String { lowercased().filter { !$0.isWhitespace && $0 != "_" && $0 != "-" } }
    var safeLabel: Bool {
        !isEmpty && count <= 128 && rangeOfCharacter(from: .controlCharacters) == nil &&
        !["未知", "未知发送者", "unknown"].contains(lowercased())
    }
}

extension ChatElement {
    var key: String { identifier.key }
    var text: String {
        let content = value.trimmed
        return content.isEmpty ? title.trimmed : content
    }
    var isContainer: Bool {
        ["AXList", "AXTable", "AXOutline", "AXScrollArea"].contains(role)
    }
    var isRow: Bool { ["AXRow", "AXListItem", "AXCell", "AXGroup", "AXStaticText"].contains(role) }
    var metadata: String {
        if !identifier.isEmpty { return key }
        return label.key
    }
    var isGroup: Bool? {
        if ["groupchat", "groupchatrow", "群聊", "群組聊天"].contains(label.key) { return true }
        if ["privatechat", "directmessage", "私聊", "单聊"].contains(label.key) { return false }
        return nil
    }

    func sessionName() throws -> String? {
        if identifier.hasPrefix("session_item_") {
            return String(identifier.dropFirst("session_item_".count)).trimmed
        }
        guard ["AXRow", "AXListItem"].contains(role) else { return nil }
        let first = title.components(separatedBy: .newlines).first?.trimmed ?? ""
        if first.safeLabel { return first }
        let labels = try children(visibleOnly: false).filter {
            $0.role == "AXStaticText" && ["sessionname", "chatname", "conversationname", "会话名称"].contains($0.metadata)
        }
        return labels.count == 1 ? labels[0].text : nil
    }
}

struct SessionEntry {
    let id: String
    let name: String
    let isGroup: Bool?
    let row: ChatElement
    let list: ChatElement?

    var summary: [String: Any] {
        var result: [String: Any] = ["id": id, "name": name]
        if let flag = isGroup { result["isGroup"] = flag }
        return result
    }
}

struct SessionWindow {
    let context: String
    private(set) var entries = [SessionEntry]()
    private var titles = [ChatElement]()
    private var panes = [ChatElement]()
    private var budget = 1500

    init(context: String, window: ChatElement) throws {
        self.context = context
        try walk(window, sessionList: nil, depth: 0)
        // A truncated or duplicate display name cannot uniquely bind an import.
        let grouped = Dictionary(grouping: entries, by: { $0.name })
        entries.removeAll { grouped[$0.name]?.count != 1 }
    }

    private mutating func walk(_ node: ChatElement, sessionList: ChatElement?, depth: Int) throws {
        budget -= 1
        guard budget >= 0, depth <= 18 else { throw SessionFailure.unavailable }
        let id = node.identifier
        let role = node.role
        let key = id.key
        guard ["AXWindow", "AXSplitGroup", "AXGroup", "AXPane", "AXWebArea", "AXLayoutArea",
               "AXBrowser", "AXColumn"].contains(role) || node.isContainer || node.isRow else { return }
        if node.isRow && id.hasPrefix("session_item_"), let name = try node.sessionName() {
            // WeChat may include message previews in AXTitle. The identifier
            // explicitly labels the session, so the previews are never needed.
            add(node, name: name, list: sessionList)
            return
        }
        if sessionList == nil, ["bigtitlelinehview", "chattitle", "conversationtitle", "sessiontitle",
                                "chatheader", "会话标题", "聊天标题"].contains(key) {
            titles.append(node)
            return
        }
        let container = node.isContainer || role == "AXGroup"
        let labels = node.isContainer ? [key, node.label.key, node.title.key] : [key]
        if container && labels.contains(where: { ["chatmessagelist", "messagelist", "messages", "chatmessages",
                                                 "消息列表", "聊天记录", "聊天消息", "消息记录"].contains($0) }) {
            panes.append(node)
            return
        }
        let isSessionList = container && labels.contains(where: {
            ["chatlist", "sessionlist", "conversationlist", "chats", "recentchats",
             "会话列表", "聊天列表", "最近会话", "最近聊天", "聊天"].contains($0)
        })
        if !isSessionList, let list = sessionList, let name = try node.sessionName() {
            add(node, name: name, list: list)
            return
        }
        if role == "AXStaticText" { return }
        for child in try node.children(visibleOnly: node.isContainer || isSessionList) {
            try walk(child, sessionList: isSessionList ? node : sessionList, depth: depth + 1)
        }
    }

    private mutating func add(_ node: ChatElement, name: String, list: ChatElement?) {
        let name = name.trimmed
        guard name.safeLabel, !name.hasSuffix("…"), !name.hasSuffix("...") else { return }
        // Opaque IDs keep names out of process arguments. Recompute on every
        // request to reject changed/recycled rows and restarted clients.
        let seed = [context, node.identifier, name, String(describing: node.isGroup)].joined(separator: "\u{0}")
        let id = SHA256.hash(data: Data(seed.utf8)).map { String(format: "%02x", $0) }.joined()
        entries.append(SessionEntry(id: id, name: name, isGroup: node.isGroup, row: node, list: list))
    }

    private func verifiedPane(_ entry: SessionEntry) throws -> ChatElement? {
        guard titles.count == 1, panes.count == 1, entry.row.selected != false else { return nil }
        let header = titles[0]
        var name = header.text
        if name.isEmpty && header.role == "AXGroup" {
            let labels = try header.children(visibleOnly: false).filter { $0.role == "AXStaticText" }
            guard labels.count == 1 else { return nil }
            name = labels[0].text
        }
        return name == entry.name ? panes[0] : nil
    }

    static func read(_ id: String, snapshot: () throws -> SessionWindow,
                     pause: () -> Void = { Thread.sleep(forTimeInterval: 0.12) }) throws -> [String: Any] {
        let initial = try snapshot()
        guard let target = initial.entries.first(where: { $0.id == id }) else { throw SessionFailure.stale }
        if try initial.verifiedPane(target) == nil {
            guard target.row.select(name: target.name, in: target.list) else { throw SessionFailure.unverified }
            pause()
        }
        for _ in 0..<8 {
            let current = try snapshot()
            guard let match = current.entries.first(where: { $0.id == id }) else { throw SessionFailure.stale }
            guard let pane = try current.verifiedPane(match) else { pause(); continue }
            var transcript = VisibleTranscript()
            for row in try pane.children(visibleOnly: true) {
                try transcript.consume(row)
            }
            let final = try snapshot()
            guard let entry = final.entries.first(where: { $0.id == id }), try final.verifiedPane(entry) != nil
            else { throw SessionFailure.unverified }
            guard !transcript.messages.isEmpty else { throw SessionFailure.no_messages }
            var result: [String: Any] = ["ok": true, "name": entry.name, "scope": "visible",
                                         "messages": transcript.messages, "skipped": transcript.skipped]
            if let flag = entry.isGroup { result["isGroup"] = flag }
            return result
        }
        throw SessionFailure.unverified
    }
}

private struct VisibleTranscript {
    var messages = [[String: Any]]()
    var skipped = 0
    private var day: DateComponents?
    private let calendar = Calendar(identifier: .gregorian)
    private let referenceDate = Date()
    private var remainingBytes = 500_000
    private var remainingNodes = 4000

    private func parts(_ text: String, _ pattern: String) -> [String]? {
        guard text.utf8.count <= 80,
              let regex = try? NSRegularExpression(pattern: pattern),
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              match.range.length == text.utf16.count else { return nil }
        return (1..<match.numberOfRanges).map { i in
            Range(match.range(at: i), in: text).map { String(text[$0]) } ?? ""
        }
    }

    private func date(_ raw: String) -> DateComponents? {
        let text = raw.trimmed
        if ["今天", "昨天", "Today", "Yesterday"].contains(text) {
            let offset = ["昨天", "Yesterday"].contains(text) ? -1 : 0
            guard let date = calendar.date(byAdding: .day, value: offset, to: referenceDate) else { return nil }
            return calendar.dateComponents([.year, .month, .day], from: date)
        }
        guard let a = parts(text, #"^(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})日?$"#),
              let y = Int(a[0]), (1990...2100).contains(y),
              let m = Int(a[1]), let d = Int(a[2]) else { return nil }
        let proposed = DateComponents(year: y, month: m, day: d)
        return proposed.isValidDate(in: calendar) ? proposed : nil
    }

    private mutating func timestamp(_ raw: String) -> (Date, String)? {
        // A date separator supplies only the calendar day. Never reuse the
        // previous bubble's time or fill in a missing year from today's date.
        guard let a = parts(raw.trimmed, #"^(?:(\d{4}[-年/.]\d{1,2}[-月/.]\d{1,2}日?|今天|昨天|Today|Yesterday)\s+)?(上午|下午|AM|PM)?\s*(\d{1,2}):([0-5]\d)(?::([0-5]\d))?$"#)
        else { return nil }
        let explicitDate = date(a[0])
        if !a[0].isEmpty && explicitDate != day { day = nil }
        guard var stamp = a[0].isEmpty ? day : explicitDate,
              var hour = Int(a[2]), let minute = Int(a[3]) else { return nil }
        if !a[1].isEmpty {
            guard (1...12).contains(hour) else { return nil }
            hour = hour % 12 + (["下午", "PM"].contains(a[1]) ? 12 : 0)
        }
        guard hour <= 23 else { return nil }
        stamp.hour = hour
        stamp.minute = minute
        stamp.second = Int(a[4]) ?? 0
        guard stamp.isValidDate(in: calendar), let instant = calendar.date(from: stamp) else { return nil }
        return (instant, a[4].isEmpty ? "minute" : "second")
    }

    private mutating func fields(_ node: ChatElement, into result: inout [String: [String]], depth: Int) throws {
        remainingNodes -= 1
        guard remainingNodes >= 0 else { throw SessionFailure.unavailable }
        guard depth <= 5, node.isRow || node.role == "AXDateTimeArea" else { return }
        if ["quotemessage", "quotetext", "replypreview", "forwardpreview", "引用"].contains(node.key) { return }
        let key = node.metadata
        let field: String
        switch key {
        case "sendername", "sender", "messagesender", "nickname", "发言人", "发送者", "昵称": field = "sender"
        case "messagetime", "time", "timestamp", "时间", "发送时间": field = "time"
        case "messagetext", "messagecontent", "chatbubbleitemview", "content", "text", "正文", "消息内容": field = "text"
        default:
            if node.role != "AXStaticText" {
                for child in try node.children(visibleOnly: false) { try fields(child, into: &result, depth: depth + 1) }
            }
            return
        }
        let value = node.text
        if !value.isEmpty { result[field, default: []].append(value) }
    }

    mutating func consume(_ row: ChatElement) throws {
        if ["date", "dateseparator", "messagedate", "timeseparator", "日期", "日期分隔", "时间分隔"].contains(row.metadata) {
            day = date(row.text)
            if day == nil, let (instant, _) = timestamp(row.text) {
                day = calendar.dateComponents([.year, .month, .day], from: instant)
            }
            return
        }
        var data = [String: [String]]()
        try fields(row, into: &data, depth: 0)
        guard data["time"]?.count == 1,
              let raw = data["time"]?.first, let (instant, precision) = timestamp(raw),
              data["sender"]?.count == 1, data["text"]?.count == 1,
              let sender = data["sender"]?.first, sender.safeLabel, let text = data["text"]?.first,
              text.utf8.count <= 32768, !["[图片]", "[视频]", "[语音]", "[文件]"].contains(text)
        else { skipped += 1; return }
        remainingBytes -= text.utf8.count
        guard remainingBytes >= 0, messages.count < 500 else { throw SessionFailure.unavailable }
        let formatter = ISO8601DateFormatter()
        formatter.timeZone = calendar.timeZone
        var message: [String: Any] = ["sender": sender, "text": text, "time": formatter.string(from: instant),
                                     "timestamp": Int(instant.timeIntervalSince1970), "timePrecision": precision]
        if row.key == "outgoingmessage" { message["isSelf"] = true }
        if row.key == "incomingmessage" { message["isSelf"] = false }
        messages.append(message)
    }
}
