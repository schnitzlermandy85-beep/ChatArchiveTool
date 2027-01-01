"""In-memory substitute for the Mac Accessibility helper in Chromium and WebKit."""


class SyntheticWindow:
    trusted = False
    started = False

    def run(self, command, platform, session=None):
        if command in ('status', 'request'):
            running, self.started = self.started, True
            if command == 'request':
                self.trusted = True
            return dict(ok=True, running=running, trusted=self.trusted)
        assert self.trusted and platform in ('WeChat', 'QQ')
        choices = ['小禾', '读书分享会', '周五交稿', '无可核对消息']
        if command == 'list':
            return dict(ok=True, omittedNames=2 if platform == 'QQ' else 0,
                        sessions=[dict(id=str(i)*64, name=name, isGroup=i == 1)
                                  for i, name in enumerate(choices)])
        assert command == 'read'
        index = int(session[0])
        if index == 3:
            return dict(ok=False, code='no_messages', error='未能核对发送者，请选择聊天文件。')
        people = ['阿岚', '小禾', '小森'] if index == 1 else ['阿岚', '小禾']
        lines = ['校样还有两张图没收到。', '我来核对，十点给你。', '谢谢你！', '都发到邮箱了。']
        rows = [dict(sender=people[i % len(people)], time=f'2026-12-11T09:{i:02d}:00+08:00',
                     text=lines[i % len(lines)], timePrecision='minute') for i in range(16)]
        return dict(ok=True, name=choices[index], scope='visible', messages=rows, skipped=2)
