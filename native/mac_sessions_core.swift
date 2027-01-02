// Semantic rules shared by the AX adapter and synthetic-tree tests. No dates,
// senders, or interaction direction are inferred from bubble position or order.
import Foundation
import CryptoKit

enum SessionFailure: String, Error {
    case invalid, permission, not_running, unavailable, stale, unverified, ambiguous_window, no_messages

    var help: String {
        switch self {
        case .invalid: return "请选择支持的客户端和当前列表中的会话。"
        case .permission: return "请在系统设置 → 隐私与安全性 → 辅助功能中允许系统列出的聊天档案应用，再重新打开应用。"
        case .not_running: return "请先打开客户端，登录后让会话列表显示在主窗口中。"
        case .unavailable: return "请展开客户端主窗口，显示最近会话并关闭弹窗。如果客户端没有提供可访问的列表，请改用文件或截图导入。"
        case .stale: return "会话列表已变化，或存在同名会话。请刷新列表并重新选择。"
        case .unverified: return "会话标题、选中状态或消息内容尚未稳定。请在客户端手动打开目标会话，等消息更新后重新选择。"
        case .ambiguous_window: return "无法核对原会话窗口。请只保留目标主窗口，手动打开原会话后再读取。"
        case .no_messages: return "当前可见消息缺少可核对的时间、发送者或正文。请在客户端显示完整消息，或使用聊天导出文件和截图导入。"
        }
    }
}

enum SessionCommand: String {
    case status, request, list, read, extend

    init(arguments: [String]) throws {
        guard arguments.count >= 2, let command = Self(rawValue: arguments[0]) else { throw SessionFailure.invalid }
        if command == .read || command == .extend {
            guard arguments.count == 3, arguments[2].utf8.count == 64,
                  arguments[2].allSatisfy({ "0123456789abcdef".contains($0) }) else { throw SessionFailure.invalid }
        } else if arguments.count != 2 {
            throw SessionFailure.invalid
        }
        self = command
    }
}

// Some list containers expose an empty row array but populate visible children.
// Only use unfiltered children when neither visibility attribute was provided.
func childCollection(visibleOnly: Bool, read: (String) -> NSArray?) -> (rows: NSArray, clip: Bool)? {
    if visibleOnly {
        let rows = read("AXVisibleRows")
        if let rows = rows, rows.count > 0 { return (rows, false) }
        if let children = read("AXVisibleChildren") { return (children, false) }
        if let empty = rows { return (empty, false) }
    }
    return read("AXChildren").map { ($0, visibleOnly) }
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
    func sameElement(as other: ChatElement) -> Bool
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
    func hasTag(_ tags: Set<String>) -> Bool {
        tags.contains(key) || tags.contains(label.key)
    }
    var isGroup: Bool? {
        if ["groupchat", "groupchatrow", "群聊", "群組聊天"].contains(label.key) { return true }
        if ["privatechat", "directmessage", "私聊", "单聊"].contains(label.key) { return false }
        return nil
    }

    // nil denotes a wrapper to descend into. Empty/unsafe names denote a
    // recognized conversation row that must be omitted but checked for selection.
    func sessionName() throws -> String? {
        let direct = identifier.hasPrefix("session_item_")
            ? String(identifier.dropFirst("session_item_".count)).trimmed : nil
        guard ["AXRow", "AXListItem"].contains(role) else { return direct }
        // An AXTitle can start with a preview. An explicit name wins over
        // that fallback, but conflicting explicit names are never resolved.
        let labels = try children(visibleOnly: false).filter {
            $0.role == "AXStaticText" && ["sessionname", "chatname", "conversationname", "会话名称", "會話名稱"].contains($0.metadata)
        }
        if !labels.isEmpty {
            guard labels.count == 1 else { return "" }
            let name = labels[0].text
            return direct == nil || direct == name ? name : ""
        }
        if let direct = direct { return direct }
        let first = title.components(separatedBy: .newlines).first?.trimmed ?? ""
        return first.isEmpty ? nil : first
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
    private(set) var omittedNames = 0
    private var sessionRows = [ChatElement]()
    private var titles = [ChatElement]()
    private var panes = [ChatElement]()
    private var budget = 1500

    init(context: String, window: ChatElement) throws {
        self.context = context
        try walk(window, sessionList: nil, depth: 0)
        // A truncated or duplicate display name cannot uniquely bind an import.
        let grouped = Dictionary(grouping: entries, by: { $0.name })
        let originalCount = entries.count
        entries.removeAll { grouped[$0.name]?.count != 1 }
        omittedNames += originalCount - entries.count
    }

    private mutating func walk(_ node: ChatElement, sessionList: ChatElement?, depth: Int) throws {
        budget -= 1
        guard budget >= 0, depth <= 18 else { throw SessionFailure.unavailable }
        let id = node.identifier
        let role = node.role
        let key = id.key
        guard ["AXWindow", "AXSplitGroup", "AXGroup", "AXPane", "AXWebArea", "AXLayoutArea",
               "AXBrowser", "AXColumn"].contains(role) || node.isContainer || node.isRow else { return }
        let explicitItem = node.isRow && id.hasPrefix("session_item_")
        if explicitItem || (sessionList != nil && ["AXRow", "AXListItem"].contains(role)),
           let name = try node.sessionName() {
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
        if role == "AXStaticText" { return }
        for child in try node.children(visibleOnly: node.isContainer || isSessionList) {
            try walk(child, sessionList: isSessionList ? node : sessionList, depth: depth + 1)
        }
    }

    private mutating func add(_ node: ChatElement, name: String, list: ChatElement?) {
        // A filtered row can still be the selected conversation.
        sessionRows.append(node)
        let name = name.trimmed
        guard name.safeLabel, !name.hasSuffix("…"), !name.hasSuffix("...") else {
            omittedNames += 1
            return
        }
        // Opaque IDs keep names out of process arguments. Recompute on every
        // request to reject changed/recycled rows and restarted clients.
        let seed = [context, node.identifier, name, String(describing: node.isGroup)].joined(separator: "\u{0}")
        let id = SHA256.hash(data: Data(seed.utf8)).map { String(format: "%02x", $0) }.joined()
        entries.append(SessionEntry(id: id, name: name, isGroup: node.isGroup, row: node, list: list))
    }

    private struct VerifiedPane {
        let element: ChatElement
        let selected: Bool?
    }

    private func visibleTitle() throws -> String? {
        guard titles.count == 1, panes.count == 1 else { return nil }
        let header = titles[0]
        var name = header.text
        if name.isEmpty && header.role == "AXGroup" {
            let labels = try header.children(visibleOnly: false).filter { $0.role == "AXStaticText" }
            guard labels.count == 1 else { return nil }
            name = labels[0].text
        }
        return name
    }

    private func verifiedPane(_ entry: SessionEntry, knownTitle: String? = nil) throws -> VerifiedPane? {
        let selected = entry.row.selected
        guard selected != false else { return nil }
        let name = try knownTitle ?? visibleTitle()
        // Some clients expose only the title, not AXSelected. A different
        // explicitly selected entry always contradicts that title.
        guard name == entry.name, !sessionRows.contains(where: { $0 !== entry.row && $0.selected == true })
        else { return nil }
        return VerifiedPane(element: panes[0], selected: selected)
    }

    func listResult(verifyWindow: () throws -> Void) -> [String: Any] {
        var result: [String: Any] = ["ok": true, "sessions": entries.map(\.summary), "omittedNames": omittedNames]
        // Entries already exclude every duplicate. Resolve the title once,
        // then check only its matching row. Never enumerate message rows here.
        if let title = try? visibleTitle(), let entry = entries.first(where: { $0.name == title }),
           (try? verifiedPane(entry, knownTitle: title)) != nil, (try? verifyWindow()) != nil {
            result["currentId"] = entry.id
        }
        return result
    }

    private static func verifiedMessages(_ match: SessionEntry, pane: VerifiedPane, previous: [ChatElement],
                                         currentOnly: Bool, snapshot: () throws -> SessionWindow) throws -> [String: Any] {
        // Reacquire all wrappers. Reusing a wrapper can return cached values.
        func recheck() throws -> VerifiedPane {
            let current = try snapshot()
            guard let entry = current.entries.first(where: { $0.id == match.id }),
                  let check = try current.verifiedPane(entry), check.selected == pane.selected,
                  !currentOnly || check.element.sameElement(as: pane.element)
            else { throw SessionFailure.unverified }
            return check
        }
        func capture(_ visible: VerifiedPane) throws -> VisibleTranscript {
            let rows = try visible.element.children(visibleOnly: true)
            // A new header can precede replacement of the previous chat's rows.
            // Reject even a partially recycled page before reading any row text.
            for row in rows where previous.contains(where: { $0.sameElement(as: row) }) {
                throw SessionFailure.unverified
            }
            // Manual paging can race with the client switching conversations
            // while AX enumerates the visible rows. Check before reading text.
            if currentOnly { _ = try recheck() }
            var transcript = VisibleTranscript()
            for row in rows { try transcript.consume(row) }
            return transcript
        }
        let first = try capture(pane)
        let transcript = try capture(recheck())
        guard first.matches(transcript) else { throw SessionFailure.unverified }
        _ = try recheck() // The user may have switched during the second read.
        guard !transcript.messages.isEmpty else { throw SessionFailure.no_messages }
        var result: [String: Any] = ["ok": true, "name": match.name, "scope": "visible",
                                     "messages": transcript.messages, "skipped": transcript.skipped]
        if let flag = match.isGroup { result["isGroup"] = flag }
        return result
    }

    // Only the user may navigate before a continuation. There is no path
    // from this entry point to selection, activation or transition retries.
    static func extend(_ id: String, snapshot: () throws -> SessionWindow) throws -> [String: Any] {
        let current = try snapshot()
        guard let target = current.entries.first(where: { $0.id == id }) else { throw SessionFailure.stale }
        guard let pane = try current.verifiedPane(target) else { throw SessionFailure.unverified }
        return try verifiedMessages(target, pane: pane, previous: [], currentOnly: true, snapshot: snapshot)
    }

    static func read(_ id: String, snapshot: () throws -> SessionWindow,
                     pause: () -> Void = { Thread.sleep(forTimeInterval: 0.12) }) throws -> [String: Any] {
        let initial = try snapshot()
        guard let target = initial.entries.first(where: { $0.id == id }) else { throw SessionFailure.stale }
        let alreadyOpen = try initial.verifiedPane(target)
        var previous = [ChatElement]()
        if alreadyOpen == nil {
            // Keep only visible element handles, never sender names or message
            // bodies from the unselected conversation. An already open target
            // needs no transition, including clients that reuse their cells.
            guard initial.panes.count <= 1 else { throw SessionFailure.unverified }
            previous = try initial.panes.first?.children(visibleOnly: true) ?? []
            guard target.row.select(name: target.name, in: target.list) else { throw SessionFailure.unverified }
            pause()
        }
        for _ in 0..<8 {
            let current = try snapshot()
            guard let match = current.entries.first(where: { $0.id == id }) else { throw SessionFailure.stale }
            guard let pane = try current.verifiedPane(match) else {
                // Only wait for a transition this request actually initiated.
                // Losing an already verified target indicates an external switch.
                guard alreadyOpen == nil else { throw SessionFailure.unverified }
                pause()
                continue
            }
            if let opened = alreadyOpen, opened.selected != pane.selected { throw SessionFailure.unverified }
            return try verifiedMessages(match, pane: pane, previous: previous, currentOnly: false, snapshot: snapshot)
        }
        throw SessionFailure.unverified
    }
}

private struct VisibleTranscript {
    var messages = [[String: Any]]()
    var skipped = 0
    private var day: DateComponents?
    private let calendar = Calendar(identifier: .gregorian)
    private let formatter = ISO8601DateFormatter()
    private let referenceDate = Date()
    private var remainingBytes = 500_000
    private var remainingNodes = 4000

    init() {
        formatter.timeZone = calendar.timeZone
    }

    func matches(_ other: VisibleTranscript) -> Bool {
        skipped == other.skipped && (messages as NSArray).isEqual(to: other.messages)
    }

    private static let calendarDay = try? NSRegularExpression(
        pattern: #"^([0-9]{4})\h*(年|[-./])\h*([0-9]{1,2})\h*(月|[-./])\h*([0-9]{1,2})(?:\h*(日))?$"#)
    // Validate any date prefix separately. T is reserved for a full ISO day
    // and a 24-hour local clock. No text outside the time field is searched.
    private static let clock = try? NSRegularExpression(
        pattern: #"^(?:([0-9]{4}-[0-9]{2}-[0-9]{2})T|([0-9]{4}[-./年月日0-9\h]+?|今天|昨天|今日|昨日|today|yesterday)(?:\h+|(?<=日)))?"#
               + #"(上午|下午|am|pm)?\h*([0-9]{1,2})[:：]([0-5][0-9])(?:[:：]([0-5][0-9]))?\h*(上午|下午|am|pm)?$"#,
        options: .caseInsensitive)

    private func parts(_ text: String, _ expression: NSRegularExpression?) -> [String]? {
        guard text.utf8.count <= 80, let regex = expression,
              let match = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              match.range.length == text.utf16.count else { return nil }
        return (1..<match.numberOfRanges).map { i in
            Range(match.range(at: i), in: text).map { String(text[$0]) } ?? ""
        }
    }

    private func date(_ raw: String) -> DateComponents? {
        let text = raw.trimmed.lowercased()
        if ["今天", "昨天", "今日", "昨日", "today", "yesterday"].contains(text) {
            let offset = ["昨天", "昨日", "yesterday"].contains(text) ? -1 : 0
            guard let date = calendar.date(byAdding: .day, value: offset, to: referenceDate) else { return nil }
            return calendar.dateComponents([.year, .month, .day], from: date)
        }
        guard let a = parts(text, Self.calendarDay),
              a[1] == "年" ? a[3] == "月" : (a[3] == a[1] && a[5].isEmpty),
              let y = Int(a[0]), (1990...2100).contains(y),
              let m = Int(a[2]), let d = Int(a[4]) else { return nil }
        let proposed = DateComponents(year: y, month: m, day: d)
        return proposed.isValidDate(in: calendar) ? proposed : nil
    }

    private func timestamp(_ raw: String) -> (Date, String)? {
        // A date separator supplies only the calendar day. Never reuse the
        // previous bubble's time or fill in a missing year from today's date.
        guard let a = parts(raw.trimmed, Self.clock), a[2].isEmpty || a[6].isEmpty else { return nil }
        let iso = !a[0].isEmpty
        let prefix = iso ? a[0] : a[1]
        let period = (a[2] + a[6]).lowercased()
        guard !iso || (period.isEmpty && a[3].count == 2),
              var stamp = prefix.isEmpty ? day : date(prefix),
              var hour = Int(a[3]), let minute = Int(a[4]) else { return nil }
        if !period.isEmpty {
            guard (1...12).contains(hour) else { return nil }
            hour = hour % 12 + (["下午", "pm"].contains(period) ? 12 : 0)
        }
        guard hour <= 23 else { return nil }
        stamp.hour = hour
        stamp.minute = minute
        stamp.second = Int(a[5]) ?? 0
        guard stamp.isValidDate(in: calendar), let instant = calendar.date(from: stamp) else { return nil }
        return (instant, a[5].isEmpty ? "minute" : "second")
    }

    private static let previews: Set<String> = [
        "quote", "quotemessage", "quotedmessage", "quotetext", "replypreview", "forwardpreview", "forwardedmessage",
        "引用", "引用消息", "引用訊息", "引用预览", "引用預覽", "转发", "轉發", "转发预览", "轉發預覽", "转发消息", "轉發訊息"
    ]
    private static let separators: Set<String> = [
        "date", "dateseparator", "messagedate", "timeseparator", "日期", "日期分隔", "时间分隔", "時間分隔"
    ]

    private static func field(_ key: String) -> String? {
        switch key {
        case "sendername", "sender", "messagesender", "nickname", "发言人", "发送者", "昵称", "發言人", "發送者", "暱稱": return "sender"
        case "messagetime", "time", "timestamp", "时间", "发送时间", "時間", "發送時間": return "time"
        case "messagetext", "messagecontent", "chatbubbleitemview", "content", "text", "正文", "消息内容", "消息內容", "訊息內容": return "text"
        default: return nil
        }
    }

    private mutating func fields(_ node: ChatElement, into result: inout [String: [String]], depth: Int) throws {
        remainingNodes -= 1
        guard remainingNodes >= 0 else { throw SessionFailure.unavailable }
        guard depth <= 5, node.isRow || node.role == "AXDateTimeArea" else { return }
        if node.hasTag(Self.previews) { return }
        guard let field = Self.field(node.metadata) else {
            if node.role != "AXStaticText" {
                for child in try node.children(visibleOnly: false) { try fields(child, into: &result, depth: depth + 1) }
            }
            return
        }
        let value = node.text
        if !value.isEmpty { result[field, default: []].append(value) }
    }

    mutating func consume(_ row: ChatElement) throws {
        if row.hasTag(Self.separators) {
            // A recycled identifier may mask a date label. Never parse a
            // conflicting message field or embedded preview as a separator.
            day = nil
            guard !row.hasTag(Self.previews), Self.field(row.key) == nil, Self.field(row.label.key) == nil,
                  !row.hasTag(["outgoingmessage", "incomingmessage"])
            else { skipped += 1; return }
            let stamp = row.text
            day = date(stamp)
            if day == nil, let (instant, _) = timestamp(stamp) {
                day = calendar.dateComponents([.year, .month, .day], from: instant)
            }
            return
        }
        var data = [String: [String]]()
        try fields(row, into: &data, depth: 0)
        guard let times = data["time"] else { skipped += 1; return }
        guard times.count == 1, let (instant, precision) = timestamp(times[0]) else {
            // An ambiguous or malformed field may conceal a date change.
            day = nil
            skipped += 1
            return
        }
        // Only a separator can establish a reusable day. A different full
        // timestamp invalidates it even when the sender/body is unavailable.
        if day != nil && calendar.dateComponents([.year, .month, .day], from: instant) != day {
            day = nil
        }
        guard data["sender"]?.count == 1, data["text"]?.count == 1,
              let sender = data["sender"]?.first, sender.safeLabel, let text = data["text"]?.first,
              text.utf8.count <= 32768, !["[图片]", "[视频]", "[语音]", "[文件]"].contains(text)
        else { skipped += 1; return }
        remainingBytes -= text.utf8.count
        guard remainingBytes >= 0, messages.count < 500 else { throw SessionFailure.unavailable }
        var message: [String: Any] = ["sender": sender, "text": text, "time": formatter.string(from: instant),
                                     "timestamp": Int(instant.timeIntervalSince1970), "timePrecision": precision]
        if row.key == "outgoingmessage" { message["isSelf"] = true }
        if row.key == "incomingmessage" { message["isSelf"] = false }
        messages.append(message)
    }
}
