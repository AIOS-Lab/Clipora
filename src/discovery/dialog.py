from __future__ import annotations

from threading import Thread

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPushButton, QSpinBox, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from .service import (
    MAGPIE_BASE, MAGPIE_MODEL, DiscoveryService, chat, list_models, parse_question,
    rank, save_task_settings, task_settings,
)


class AssistantDialog(QDialog):
    locate_requested = pyqtSignal(str)
    _finished = pyqtSignal(object, object, str)

    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AI 对话与记忆检索")
        self.setModal(False)
        self.resize(780, 570)
        self.service = DiscoveryService(manager) if manager is not None else None
        self._items = []
        self._busy = False
        self._search_version = 0
        self._finished.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self.tabs = tabs = QTabWidget(self)
        tabs.addTab(self._search_page(), "检索")
        tabs.addTab(self._settings_page(), "模型设置")
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(self.status)

    def reject(self):
        if self.isWindow():
            super().reject()
        else:
            self.window().hide()

    def _search_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("搜索文字、备注、路径或标签")
        self.query_edit.returnPressed.connect(self.run_search)
        self.type_combo = QComboBox()
        for name, value in (("全部", "all"), ("文本", "text"), ("图片", "image"), ("视频", "video")):
            self.type_combo.addItem(name, value)
        self.days_spin = QSpinBox()
        self.days_spin.setRange(0, 36500)
        self.days_spin.setSpecialValueText("不限时间")
        self.days_spin.setSuffix(" 天内")
        self.question = QLineEdit()
        self.question.setPlaceholderText("例如 昨天包含「进度」的文本有哪些？")
        form.addRow("关键词", self.query_edit)
        form.addRow("类型", self.type_combo)
        form.addRow("时间", self.days_spin)
        form.addRow("向模型提问", self.question)
        layout.addLayout(form)
        layout.addLayout(self._buttons(("本地检索", self.run_search), ("发送问题与最多 10 条候选片段", self.ask)))
        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(self._locate_selected)
        layout.addWidget(self.results, 2)
        layout.addLayout(self._buttons(("定位", self._locate_selected), ("复制", self._copy_selected),
                                       ("切换收藏", self._favorite_selected)))
        self.answer = QTextBrowser()
        self.answer.setPlaceholderText("模型回答")
        layout.addWidget(self.answer, 1)
        return page

    @staticmethod
    def _buttons(*actions):
        row = QHBoxLayout()
        for label, action in actions:
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch()
        return row

    def _settings_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.task_tabs = QTabWidget()
        layout.addWidget(self.task_tabs)
        for task, label in (("query", "查询"), ("translate", "翻译"), ("classify", "分类")):
            editor = QWidget()
            form = QFormLayout(editor)
            config = task_settings(task)
            base, key, model = QLineEdit(config["api_base"]), QLineEdit(config["api_key"]), QComboBox()
            key.setEchoMode(QLineEdit.EchoMode.Password)
            model.setEditable(True)
            model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            model.setCurrentText(config["model"])
            form.addRow("接口地址", base)
            form.addRow("API Key", key)
            form.addRow("模型 ID", model)
            if task == "classify":
                form.addRow(QLabel("分类沿用原记忆分析配置。"))

            def draft(task=task, base=base, key=key, model=model):
                current = task_settings(task)
                secret = key.text().strip()
                if task == "classify" and not secret and base.text().strip() == current["api_base"]:
                    secret = current["resolved_api_key"] if not current["api_key"] else ""
                return current | {"api_base": base.text().strip(), "api_key": key.text().strip(),
                                  "resolved_api_key": secret, "model": model.currentText().strip()}

            form.addRow(self._buttons(
                ("Magpie NVIDIA 预设", lambda _, base=base, key=key, model=model: self._preset(base, key, model)),
                ("刷新模型", lambda _, draft=draft, model=model: self._refresh(draft(), model)),
                ("连接测试", lambda _, draft=draft: self._connection_test(draft())),
                ("保存", lambda _, task=task, draft=draft: self._save(task, draft())),
            ))
            self.task_tabs.addTab(editor, label)
        return page

    @staticmethod
    def _preset(base, key, model):
        if base.text().strip() != MAGPIE_BASE:
            key.clear()
        base.setText(MAGPIE_BASE)
        model.setCurrentText(MAGPIE_MODEL)

    def _refresh(self, config, model):
        def populate(models):
            current = model.currentText()
            model.clear()
            model.addItems(models)
            model.setCurrentText(current)
            self.status.setText(f"已读取 {len(models)} 个模型，可从下拉列表选择或手填。")

        self._start(lambda: list_models(config), populate, "正在读取模型列表…")

    def _connection_test(self, config):
        self._start(lambda: chat(config, "请回复 OK。"), lambda _: self.status.setText("连接成功。"),
                    "正在发送测试消息…")

    def _save(self, task, config):
        if not config["api_base"] or not config["model"]:
            self.status.setText("请填写接口地址和模型 ID。")
            return
        if task == "classify" and not config["api_key"] and config["api_base"] not in (MAGPIE_BASE, task_settings(task)["api_base"]):
            self.status.setText("更换分类接口时，请填写该接口的 API Key。")
            return
        try:
            save_task_settings(task, config)
        except RuntimeError as error:
            self.status.setText(str(error))
        else:
            self.status.setText("模型设置已保存。")

    def _start(self, work, callback, message):
        if self._busy:
            self.status.setText("已有模型请求正在处理。")
            return
        self._busy = True
        self.status.setText(message)
        finished = self._finished

        def run():
            result, error_text = None, ""
            try:
                result = work()
            except RuntimeError as error:
                error_text = str(error)
            except Exception:
                error_text = "模型操作失败。"
            try:
                finished.emit(callback, result, error_text)
            except RuntimeError:
                pass

        Thread(target=run, daemon=True).start()

    def _complete(self, callback, result, error):
        self._busy = False
        if error:
            self.status.setText(error)
        else:
            callback(result)

    def _set_results(self, items):
        self._items = items
        self.results.clear()
        for item in items:
            label = item.get("analysis_title") or item.get("content_preview") or str(item["id"])
            star = "★ " if item.get("is_favorite") else ""
            self.results.addItem(star + " ".join(label.split())[:160])
        if items:
            self.results.setCurrentRow(0)

    def run_search(self):
        self._search()

    def _search(self, question=""):
        if self.service is None:
            return []
        self._search_version += 1
        self.answer.clear()
        try:
            filters = parse_question(question)
            items = self.service.search(
                self.query_edit.text().strip() or filters.text,
                item_type=self.type_combo.currentData() if self.type_combo.currentIndex() else filters.item_type,
                days=self.days_spin.value() or None, start=filters.start, end=filters.end,
            )
        except RuntimeError as error:
            self._set_results([])
            self.status.setText(str(error))
            return []
        self._set_results(items)
        self.status.setText(f"本地找到 {len(items)} 条。" if items else "没有匹配的本地条目。")
        return items

    def ask(self):
        question = self.question.text().strip()
        if not question:
            self.status.setText("请输入问题。")
            return
        if self._busy:
            self.status.setText("已有模型请求正在处理。")
            return
        items = self._search(question)
        if not items:
            return
        version = self._search_version

        def display(result):
            if version != self._search_version:
                return
            answer, ids = result
            entries = {str(item["id"]): item for item in items}
            self._set_results([entries[item_id] for item_id in ids])
            self.answer.setPlainText(answer)
            self.status.setText(f"模型匹配 {len(ids)} 条。" if ids else "模型没有返回匹配条目。")

        self._start(lambda: rank(question, items), display, "正在发送本地候选片段…")

    def _selected(self):
        row = self.results.currentRow()
        return self._items[row] if 0 <= row < len(self._items) else None

    def _locate_selected(self):
        item = self._selected()
        if item is not None:
            if item['type'] == 'video':
                from pathlib import Path
                from PyQt6.QtCore import QUrl
                from PyQt6.QtGui import QDesktopServices
                path = Path(item['asset_path'])
                if path.suffix.lower() != '.mp4' or not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                    self.status.setText('录屏文件已移动或无法播放。')
                return
            self.locate_requested.emit(str(item["id"]))

    def _copy_selected(self):
        item = self._selected()
        if item is not None:
            try:
                self.service.copy(item)
            except RuntimeError as error:
                self.status.setText(str(error))

    def _favorite_selected(self):
        item = self._selected()
        if item is not None:
            enabled = not item.get("is_favorite", False)
            self.service.favorite(item["id"], enabled)
            item["is_favorite"] = enabled
            row = self.results.currentRow()
            self._set_results(self._items)
            self.results.setCurrentRow(row)
