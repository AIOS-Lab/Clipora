import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import QInputDialog, QMessageBox

from core.global_hotkey import WindowsHotkeyFilter


class _MediaFilter(WindowsHotkeyFilter):
    def register_combo(self, modifiers, vk):
        self.registered = bool(self.user32 and self.user32.RegisterHotKey(
            None, self.hotkey_id, modifiers | 0x4000, vk))
        return self.registered


def _make_filter(hotkey_id, callback, native):
    """按平台选择热键后端：macOS 用 NSEvent 监控，其余用 Windows 消息过滤。"""
    if sys.platform == "darwin" and native is None:
        from core.mac_hotkey import MacHotkeyMonitor

        return MacHotkeyMonitor(hotkey_id, callback)
    return _MediaFilter(hotkey_id, callback, user32=native)


def _parse(text):
    value = QKeySequence.fromString(text, QKeySequence.SequenceFormat.PortableText)
    canonical = value.toString(QKeySequence.SequenceFormat.PortableText)
    parts = canonical.split('+')
    flags = {'Alt': 1, 'Ctrl': 2, 'Shift': 4, 'Meta': 8}
    if value.count() != 1 or len(parts) < 2 or any(p not in flags for p in parts[:-1]):
        raise ValueError('请输入组合键，例如 Ctrl+Alt+F8。')
    key = parts[-1]
    if len(key) == 1 and key in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789':
        vk = ord(key)
    elif key.startswith('F') and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 111 + int(key[1:])
    else:
        raise ValueError('主键支持字母、数字或 F1 至 F24。')
    return canonical, sum(flags[p] for p in parts[:-1]), vk


class MediaKeys:
    defaults = {'paste': 'Ctrl+Shift+V', 'capture': 'Ctrl+Alt+Q', 'record': 'Ctrl+Alt+R'}
    identifiers = {'paste': 0xA10C, 'capture': 0xA110, 'record': 0xA112}

    def __init__(self, tray, settings, native=None):
        self.tray = tray
        self.settings = settings
        self.native = native
        self.active = {}
        self.actions = {'paste': tray.menu.addAction('快捷粘贴'), 'capture': tray.screenshot_action, 'record': tray.record_action}
        self.labels = {k: action.text() for k, action in self.actions.items()}
        self.menu = tray.menu.addMenu('快捷键与列表')
        tray.menu.insertMenu(tray.auto_popup_action, self.menu)
        self.options = {}
        for index, key in enumerate(self.defaults):
            self.options[key] = self.menu.addAction('')
            self.options[key].triggered.connect(lambda checked=False, k=key: self.edit(k))
            error = self.change(key, self.current(key), persist=False)
            if error:
                self.options[key].setText(self.labels[key] + '（快捷键不可用）')
                QTimer.singleShot(500 + 500 * index, lambda msg=error: tray.show_message('快捷键未注册', msg))
        self.menu.addSeparator()
        self.menu.addAction('最近记录数量…').triggered.connect(self.edit_limit)
        tray.app.aboutToQuit.connect(self.close)

    def current(self, key):
        return self.settings.value('hotkeys/' + key, self.defaults[key], type=str)

    def change(self, key, text, persist=True):
        text = text.strip()
        old = self.active.get(key)
        if text:
            try:
                text, modifiers, vk = _parse(text)
            except ValueError as exc:
                return str(exc)
            if any(text == self.current(k) for k in self.actions if k != key):
                return f'{text} 已分配给其他操作。'
            if old and text == self.current(key):
                return ''
            base = self.identifiers[key]
            identifier = base + int(old is not None and old.hotkey_id == base)
            candidate = _make_filter(identifier, self.actions[key].trigger, self.native)
            if not candidate.register_combo(modifiers, vk):
                return f'{text} 已被占用或系统拒绝注册，请在「设置 → 全局快捷键」中换一个组合。'
        if old:
            if isinstance(old, _MediaFilter):
                self.tray.app.removeNativeEventFilter(old)
            self.active.pop(key).unregister()
        if text:
            self.active[key] = candidate
            if isinstance(candidate, _MediaFilter):
                self.tray.app.installNativeEventFilter(candidate)
        if persist:
            self.settings.setValue('hotkeys/' + key, text)
            self.settings.sync()
        label = self.labels[key] + ('\t' + text if text else '')
        self.actions[key].setText(label)
        self.options[key].setText(label)
        return ''

    def edit(self, key):
        text, accepted = QInputDialog.getText(None, self.labels[key], '输入组合键，留空可取消注册。', text=self.current(key))
        if accepted:
            error = self.change(key, text)
            if error:
                QMessageBox.warning(None, '无法设置快捷键', error)

    def edit_limit(self):
        limit = self.settings.value('quick_paste/recent_limit', 100, type=int)
        limit, accepted = QInputDialog.getInt(None, '快捷粘贴', '最近记录数量（只影响列表，搜索覆盖全部历史）', limit, 50, 100)
        if accepted:
            self.settings.setValue('quick_paste/recent_limit', limit)
            self.settings.sync()

    def close(self):
        for hotkey in self.active.values():
            if isinstance(hotkey, _MediaFilter):
                self.tray.app.removeNativeEventFilter(hotkey)
            hotkey.unregister()
        self.active.clear()
