"""In-memory substitute for the Mac Accessibility helper in Chromium and WebKit."""
import datetime as dt


class SyntheticWindow:
    trusted = False
    started = False
    active = None
    page = 0

    def __init__(self, opened=None):
        # Each fresh list simulates the user returning to this conversation.
        self.opened = opened or {}

    def run(self, command, platform, session=None):
        if command in ('status', 'request'):
            running, self.started = self.started, True
            if command == 'request':
                self.trusted = True
            return dict(ok=True, running=running, trusted=self.trusted)
        assert self.trusted and platform in ('WeChat', 'QQ')
        choices = ['小禾', '读书分享会', '周五交稿', '无可核对消息']
        if platform == 'QQ':
            choices.append('仅单方发言')
        if command == 'list':
            result = dict(ok=True, omittedNames=2 if platform == 'QQ' else 0,
                          sessions=[dict(id=str(i)*64, name=name, isGroup=i == 1)
                                    for i, name in enumerate(choices)])
            if platform in self.opened:
                item = result['sessions'][choices.index(self.opened[platform])]
                result['currentId'] = item['id']
                self.active = (platform, item['id'])
                self.page = -1  # The first non-switching read returns screen zero.
            return result
        if command == 'read':
            self.active = (platform, session)
            self.page = 0
        else:
            assert command == 'extend' and self.active == (platform, session)
            # Two manual upward scrolls. A third click without a scroll must
            # leave the existing preview untouched, even with repeated texts.
            self.page = min(2, self.page + 1)
        index = int(session[0])
        if index == 3:
            return dict(ok=False, code='no_messages', error='未能核对发送者，请选择聊天文件。')
        people = ['阿岚', '小禾', '小森'] if index == 1 else ['阿岚', '小禾']
        lines = ['校样还有两张图没收到。', '我来核对，十点给你。', '谢谢你！', '都发到邮箱了。']
        anchor = dt.datetime.fromisoformat('2026-12-11T09:00:00+08:00')
        start = -7 * self.page
        rows = [dict(sender=people[0] if index == 4 and i >= 0 else people[i % len(people)],
                     time=(anchor + dt.timedelta(minutes=i)).isoformat(),
                     text=lines[i % len(lines)], timePrecision='minute')
                for i in range(start, start + 10 if start else 16)]
        return dict(ok=True, name=choices[index], scope='visible', messages=rows, skipped=2)
