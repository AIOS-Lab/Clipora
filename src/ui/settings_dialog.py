from PyQt6.QtCore import QRect, Qt, QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QGuiApplication, QKeyEvent
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.ai_bridge import AIBridge
from core.app_settings import AppSettings


# 预置模型列表（用户也可以手动输入自定义模型）
DEFAULT_MODELS = [
    "Pro/zai-org/GLM-5",
    "Pro/MiniMaxAI/MiniMax-M2.5",
    "Qwen/Qwen2.5-7B-Instruct",
    "Qwen/Qwen2.5-14B-Instruct",
    "Qwen/Qwen2.5-72B-Instruct",
    "deepseek-ai/DeepSeek-V3",
    "deepseek-ai/DeepSeek-R1",
    "THUDM/glm-4-9b-chat",
    "meta-llama/Meta-Llama-3.1-8B-Instruct",
]

MEMORY_ANALYSIS_MODELS = [
    "gpt-5.4-mini",
    "gpt-5.4",
    "gpt-5.5",
]

SILICONFLOW_SIGNUP_URL = "https://cloud.siliconflow.cn/i/hXblpAps"


class LLMSettingsDialog(QDialog):
    GEOMETRY_VERSION = 2

    def __init__(self, parent=None, first_launch: bool = False):
        super().__init__(parent)
        self.first_launch = first_launch
        self.setWindowTitle("LLM 设置")
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setMinimumSize(540, 400)
        self.resize(720, 560)
        self._settings = AppSettings.settings()
        self._has_saved_geometry = False

        self._build_ui()
        self._load_settings()
        self._restore_geometry()

    def _build_ui(self):
        self.setStyleSheet("background: #12161B;")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 12, 12, 12)
        main_layout.setSpacing(0)

        self.container = QWidget()
        self.container.setObjectName("container")
        self.container.setStyleSheet(
            """
            #container {
                background-color: #202327;
                color: #F5F7FA;
                border-radius: 12px;
                border: 1px solid #3A414A;
            }
            QScrollArea {
                border: none;
                background: transparent;
            }
            QGroupBox {
                border: 1px solid #303741;
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 12px;
                background-color: #171B20;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 4px;
                color: #DDE3EA;
            }
            QLabel {
                border: none;
                background: transparent;
            }
            QLabel[hint="true"] {
                color: #98A3AF;
            }
            QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {
                border: 1px solid #303741;
                background-color: #111418;
                color: #E9EEF5;
                padding: 6px 8px;
                font-size: 13px;
                border-radius: 6px;
            }
            QComboBox {
                padding-right: 22px;
            }
            QComboBox QAbstractItemView {
                background-color: #111418;
                color: #E9EEF5;
                selection-background-color: #245D8C;
                outline: 0;
            }
            QCheckBox {
                color: #DDE3EA;
                spacing: 6px;
            }
            QPushButton {
                background-color: #2B3440;
                color: white;
                padding: 7px 12px;
                border-radius: 6px;
                border: 1px solid #3B4756;
            }
            QPushButton:hover {
                background-color: #354251;
            }
            QPushButton:disabled {
                color: #8C96A3;
                background-color: #252B33;
                border-color: #2B323B;
            }
            QPushButton[accent="true"] {
                background-color: #0E639C;
                border-color: #167DC2;
            }
            QPushButton[accent="true"]:hover {
                background-color: #1177BB;
            }
            """
        )

        layout = QVBoxLayout(self.container)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        self.title_label = QLabel("LLM 设置")
        self.title_label.setFont(QFont("Microsoft YaHei UI", 13, QFont.Weight.Bold))

        self.subtitle_label = QLabel("这里同时管理通用模型调用、记忆分析和高级参数；长内容会自动滚动，不再撑破桌面。")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setStyleSheet("color: #9FAAB6;")

        header_layout = QVBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(4)
        header_layout.addWidget(self.title_label)
        header_layout.addWidget(self.subtitle_label)
        layout.addLayout(header_layout)

        self.advanced_mode_check = QCheckBox("显示高级参数")
        self.advanced_mode_check.setToolTip("展开 Temperature、max_tokens、CoT、tool_choice 等高级配置")
        self.advanced_mode_check.toggled.connect(self._update_advanced_visibility)
        layout.addWidget(self.advanced_mode_check)

        if self.first_launch:
            first_launch_banner = QWidget()
            first_launch_banner.setStyleSheet(
                """
                QWidget {
                    background-color: #14324A;
                    border: 1px solid #2D5D86;
                    border-radius: 8px;
                }
                """
            )
            banner_layout = QHBoxLayout(first_launch_banner)
            banner_layout.setContentsMargins(12, 10, 12, 10)
            banner_layout.setSpacing(10)

            banner_label = QLabel(
                "首次使用只需要先填好通用 API Key。保存后程序会继续停留在系统托盘后台。"
            )
            banner_label.setWordWrap(True)
            banner_label.setStyleSheet("color: #D7EDFF;")
            banner_layout.addWidget(banner_label, 1)

            self.signup_link = QLabel(
                '<a href="https://cloud.siliconflow.cn/i/hXblpAps">免费获取 硅基流动 API Key</a>'
            )
            self.signup_link.setOpenExternalLinks(False)
            self.signup_link.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextBrowserInteraction
            )
            self.signup_link.setToolTip("注册即获得 16 元活动代金券")
            self.signup_link.setStyleSheet("QLabel { color: #8FC7FF; }")
            self.signup_link.linkActivated.connect(self._open_signup_link)
            banner_layout.addWidget(self.signup_link, 0, Qt.AlignmentFlag.AlignRight)
            layout.addWidget(first_launch_banner)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.viewport().setStyleSheet("background: transparent;")

        self.scroll_content = QWidget()
        self.scroll_content.setObjectName("scrollContent")
        self.scroll_content.setStyleSheet("background: transparent;")
        scroll_layout = QVBoxLayout(self.scroll_content)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setSpacing(12)

        scroll_layout.addWidget(
            self._build_general_section(),
        )
        scroll_layout.addWidget(
            self._build_memory_section(),
        )
        scroll_layout.addStretch()

        self.scroll_area.setWidget(self.scroll_content)
        layout.addWidget(self.scroll_area, 1)

        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(10)

        footer_hint = QLabel("输出长度仍在 Prompt 设置中控制。日志可在数据目录的 logs 中查看。")
        footer_hint.setWordWrap(True)
        footer_hint.setProperty("hint", True)
        footer_hint.setToolTip(str(AIBridge.get_log_path()))
        footer_layout.addWidget(footer_hint, 1)

        restore_btn = QPushButton("恢复默认")
        restore_btn.clicked.connect(self._restore_defaults)
        footer_layout.addWidget(restore_btn)

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        footer_layout.addWidget(cancel_btn)

        save_btn = QPushButton("保存")
        save_btn.setProperty("accent", True)
        save_btn.clicked.connect(self._save_and_close)
        footer_layout.addWidget(save_btn)

        layout.addLayout(footer_layout)
        main_layout.addWidget(self.container)

    def _build_general_section(self):
        group = QGroupBox("通用接口")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        hint = QLabel("通用 API Key 和模型会被 AI 优化直接使用；记忆分析可以复用这里的 Key。")
        hint.setWordWrap(True)
        hint.setProperty("hint", True)
        layout.addWidget(hint)

        form = self._create_form_layout()

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setPlaceholderText("sk-xxxxxxxxxxxxxxxxxxxxxxxx")
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setClearButtonEnabled(True)
        form.addRow("API Key：", self.api_key_edit)

        self.api_base_edit = QLineEdit()
        self.api_base_edit.setPlaceholderText("https://api.siliconflow.cn/v1/chat/completions")
        self.api_base_edit.setClearButtonEnabled(True)
        form.addRow("API Base：", self.api_base_edit)

        self.model_combo = self._create_combo(
            DEFAULT_MODELS,
            placeholder="支持手动输入自定义模型",
            minimum_contents_length=24,
        )
        form.addRow("模型：", self.model_combo)
        layout.addLayout(form)

        self.general_advanced_group = QGroupBox("高级参数")
        advanced_form = self._create_form_layout()

        self.temperature_spin = QDoubleSpinBox()
        self.temperature_spin.setRange(0.0, 2.0)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setDecimals(1)
        advanced_form.addRow("Temperature：", self.temperature_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(10, 180)
        self.timeout_spin.setSuffix(" 秒")
        advanced_form.addRow("请求超时：", self.timeout_spin)

        self.max_tokens_enabled_check = QCheckBox("启用 max_tokens 高级限制")
        self.max_tokens_enabled_check.toggled.connect(self._update_general_max_tokens_state)
        advanced_form.addRow(self.max_tokens_enabled_check)

        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(128, 4096)
        self.max_tokens_spin.setSingleStep(128)
        self.max_tokens_spin.setSuffix(" tokens")
        advanced_form.addRow("max_tokens：", self.max_tokens_spin)

        self.enable_thinking_check = QCheckBox("启用思维链 / CoT")
        advanced_form.addRow(self.enable_thinking_check)
        self.general_advanced_group.setLayout(advanced_form)
        layout.addWidget(self.general_advanced_group)

        if not self.first_launch:
            helper_row = QHBoxLayout()
            helper_row.setContentsMargins(0, 0, 0, 0)
            helper_row.setSpacing(6)

            helper_label = QLabel("还没有 API Key？")
            helper_label.setProperty("hint", True)
            helper_row.addWidget(helper_label)

            self.signup_link = QLabel(
                '<a href="https://cloud.siliconflow.cn/i/hXblpAps">免费获取 硅基流动 API Key</a>'
            )
            self.signup_link.setOpenExternalLinks(False)
            self.signup_link.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextBrowserInteraction
            )
            self.signup_link.setToolTip("注册即获得 16 元活动代金券")
            self.signup_link.setStyleSheet("QLabel { color: #8FC7FF; }")
            self.signup_link.linkActivated.connect(self._open_signup_link)
            helper_row.addWidget(self.signup_link)
            helper_row.addStretch()
            layout.addLayout(helper_row)

        return group

    def _build_memory_section(self):
        group = QGroupBox("记忆分析")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        hint = QLabel(
            "用于手动把剪贴板文本整理成标题、摘要、标签和建议分类；图片 OCR / 多模态字段先保留接口，不在本版强制接入。"
        )
        hint.setWordWrap(True)
        hint.setProperty("hint", True)
        layout.addWidget(hint)

        form = self._create_form_layout()

        self.memory_enabled_check = QCheckBox("启用记忆分析")
        self.memory_enabled_check.toggled.connect(self._update_memory_controls_state)
        form.addRow(self.memory_enabled_check)

        self.auto_analyze_text_check = QCheckBox("复制文本后自动分析（默认关闭）")
        self.auto_analyze_text_check.setToolTip(
            "通常建议保持关闭，需要整理时在主面板手动点击“分析记忆”。"
        )
        form.addRow(self.auto_analyze_text_check)

        self.memory_api_key_edit = QLineEdit()
        self.memory_api_key_edit.setPlaceholderText("本机 Magpie 可留空，只有相同接口才共用密钥")
        self.memory_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.memory_api_key_edit.setClearButtonEnabled(True)
        form.addRow("专用 API Key：", self.memory_api_key_edit)

        self.memory_api_base_edit = QLineEdit()
        self.memory_api_base_edit.setPlaceholderText("http://127.0.0.1:3425/v1/chat/completions")
        self.memory_api_base_edit.setClearButtonEnabled(True)
        form.addRow("专用 API Base：", self.memory_api_base_edit)

        self.memory_model_combo = self._create_combo(
            MEMORY_ANALYSIS_MODELS,
            placeholder="默认 gpt-5.4-mini",
            minimum_contents_length=18,
        )
        form.addRow("模型：", self.memory_model_combo)
        layout.addLayout(form)

        self.memory_advanced_group = QGroupBox("记忆分析高级参数")
        memory_advanced_form = self._create_form_layout()

        self.memory_temperature_spin = QDoubleSpinBox()
        self.memory_temperature_spin.setRange(0.0, 2.0)
        self.memory_temperature_spin.setSingleStep(0.1)
        self.memory_temperature_spin.setDecimals(1)
        memory_advanced_form.addRow("Temperature：", self.memory_temperature_spin)

        self.memory_timeout_spin = QSpinBox()
        self.memory_timeout_spin.setRange(10, 180)
        self.memory_timeout_spin.setSuffix(" 秒")
        memory_advanced_form.addRow("请求超时：", self.memory_timeout_spin)

        self.memory_max_tokens_enabled_check = QCheckBox("启用 max_tokens 高级限制")
        self.memory_max_tokens_enabled_check.toggled.connect(
            self._update_memory_max_tokens_state
        )
        memory_advanced_form.addRow(self.memory_max_tokens_enabled_check)

        self.memory_max_tokens_spin = QSpinBox()
        self.memory_max_tokens_spin.setRange(128, 4096)
        self.memory_max_tokens_spin.setSingleStep(128)
        self.memory_max_tokens_spin.setSuffix(" tokens")
        memory_advanced_form.addRow("max_tokens：", self.memory_max_tokens_spin)

        self.memory_enable_thinking_check = QCheckBox("启用思维链 / CoT")
        memory_advanced_form.addRow(self.memory_enable_thinking_check)

        self.force_tool_choice_check = QCheckBox("强制 tool_choice")
        memory_advanced_form.addRow(self.force_tool_choice_check)
        self.memory_advanced_group.setLayout(memory_advanced_form)
        layout.addWidget(self.memory_advanced_group)

        memory_hint = QLabel(
            "记忆分析使用专用配置。仅在接口地址相同且专用密钥留空时复用通用密钥。自动分析默认关闭，可在托盘的智能整理队列中启用。"
        )
        memory_hint.setWordWrap(True)
        memory_hint.setProperty("hint", True)
        layout.addWidget(memory_hint)

        return group

    def _create_form_layout(self):
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        return form

    def _create_combo(self, items: list[str], *, placeholder: str, minimum_contents_length: int):
        combo = QComboBox()
        combo.setEditable(True)
        combo.addItems(items)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(minimum_contents_length)
        if combo.lineEdit() is not None:
            combo.lineEdit().setPlaceholderText(placeholder)
            combo.lineEdit().setClearButtonEnabled(True)
        return combo

    def _open_signup_link(self, _link: str):
        QDesktopServices.openUrl(QUrl(SILICONFLOW_SIGNUP_URL))

    def _set_combo_text(self, combo: QComboBox, text: str):
        index = combo.findText(text)
        combo.blockSignals(True)
        if index >= 0:
            combo.setCurrentIndex(index)
        else:
            combo.setCurrentText(text)
        combo.blockSignals(False)

    def _load_settings(self):
        llm_config = AppSettings.load_llm_settings()
        memory_config = AppSettings.load_memory_analysis_settings()

        self.api_key_edit.setText(llm_config["api_key"])
        self.api_base_edit.setText(llm_config["api_base"])
        self._set_combo_text(self.model_combo, llm_config["model"])
        self.temperature_spin.setValue(llm_config["temperature"])
        self.timeout_spin.setValue(llm_config["timeout"])
        self.max_tokens_spin.setValue(llm_config["max_tokens"])
        self.max_tokens_enabled_check.setChecked(llm_config["max_tokens_enabled"])
        self.enable_thinking_check.setChecked(llm_config["enable_thinking"])

        self.memory_enabled_check.setChecked(memory_config["enabled"])
        self.auto_analyze_text_check.setChecked(memory_config["auto_analyze_text"])
        self.memory_api_key_edit.setText(memory_config["api_key"])
        self.memory_api_base_edit.setText(memory_config["api_base"])
        self._set_combo_text(self.memory_model_combo, memory_config["model"])
        self.memory_temperature_spin.setValue(memory_config["temperature"])
        self.memory_timeout_spin.setValue(memory_config["timeout"])
        self.memory_max_tokens_spin.setValue(memory_config["max_tokens"])
        self.memory_max_tokens_enabled_check.setChecked(memory_config["max_tokens_enabled"])
        self.memory_enable_thinking_check.setChecked(memory_config["enable_thinking"])
        self.force_tool_choice_check.setChecked(memory_config["force_tool_choice"])

        self._update_general_max_tokens_state(self.max_tokens_enabled_check.isChecked())
        self._update_memory_controls_state(self.memory_enabled_check.isChecked())
        self._update_memory_max_tokens_state(
            self.memory_max_tokens_enabled_check.isChecked()
        )
        self._update_advanced_visibility(self.advanced_mode_check.isChecked())

    def _restore_defaults(self):
        llm_defaults = AppSettings.default_llm_settings()
        memory_defaults = AppSettings.default_memory_analysis_settings()

        self.api_key_edit.setText(llm_defaults["api_key"])
        self.api_base_edit.setText(llm_defaults["api_base"])
        self._set_combo_text(self.model_combo, llm_defaults["model"])
        self.temperature_spin.setValue(llm_defaults["temperature"])
        self.timeout_spin.setValue(llm_defaults["timeout"])
        self.max_tokens_spin.setValue(llm_defaults["max_tokens"])
        self.max_tokens_enabled_check.setChecked(llm_defaults["max_tokens_enabled"])
        self.enable_thinking_check.setChecked(llm_defaults["enable_thinking"])

        self.memory_enabled_check.setChecked(memory_defaults["enabled"])
        self.auto_analyze_text_check.setChecked(memory_defaults["auto_analyze_text"])
        self.memory_api_key_edit.setText(memory_defaults["api_key"])
        self.memory_api_base_edit.setText(memory_defaults["api_base"])
        self._set_combo_text(self.memory_model_combo, memory_defaults["model"])
        self.memory_temperature_spin.setValue(memory_defaults["temperature"])
        self.memory_timeout_spin.setValue(memory_defaults["timeout"])
        self.memory_max_tokens_spin.setValue(memory_defaults["max_tokens"])
        self.memory_max_tokens_enabled_check.setChecked(
            memory_defaults["max_tokens_enabled"]
        )
        self.memory_enable_thinking_check.setChecked(memory_defaults["enable_thinking"])
        self.force_tool_choice_check.setChecked(memory_defaults["force_tool_choice"])
        self._update_advanced_visibility(self.advanced_mode_check.isChecked())

    def _save_and_close(self):
        AppSettings.save_llm_settings(
            {
                "api_key": self.api_key_edit.text().strip(),
                "api_base": self.api_base_edit.text().strip(),
                "model": self.model_combo.currentText().strip(),
                "temperature": self.temperature_spin.value(),
                "timeout": self.timeout_spin.value(),
                "max_tokens": self.max_tokens_spin.value(),
                "max_tokens_enabled": self.max_tokens_enabled_check.isChecked(),
                "enable_thinking": self.enable_thinking_check.isChecked(),
            }
        )
        AppSettings.save_memory_analysis_settings(
            {
                "enabled": self.memory_enabled_check.isChecked(),
                "auto_analyze_text": self.auto_analyze_text_check.isChecked(),
                "api_key": self.memory_api_key_edit.text().strip(),
                "api_base": self.memory_api_base_edit.text().strip(),
                "model": self.memory_model_combo.currentText().strip(),
                "temperature": self.memory_temperature_spin.value(),
                "timeout": self.memory_timeout_spin.value(),
                "max_tokens": self.memory_max_tokens_spin.value(),
                "max_tokens_enabled": self.memory_max_tokens_enabled_check.isChecked(),
                "enable_thinking": self.memory_enable_thinking_check.isChecked(),
                "force_tool_choice": self.force_tool_choice_check.isChecked(),
            }
        )
        self.accept()

    def _update_general_max_tokens_state(self, enabled: bool):
        self.max_tokens_spin.setEnabled(enabled)

    def _update_memory_max_tokens_state(self, enabled: bool):
        self.memory_max_tokens_spin.setEnabled(enabled and self.memory_enabled_check.isChecked())

    def _update_memory_controls_state(self, enabled: bool):
        for widget in (
            self.auto_analyze_text_check,
            self.memory_api_key_edit,
            self.memory_api_base_edit,
            self.memory_model_combo,
            self.memory_temperature_spin,
            self.memory_timeout_spin,
            self.memory_max_tokens_enabled_check,
            self.memory_max_tokens_spin,
            self.memory_enable_thinking_check,
            self.force_tool_choice_check,
        ):
            widget.setEnabled(enabled)
        self._update_memory_max_tokens_state(self.memory_max_tokens_enabled_check.isChecked())

    def _update_advanced_visibility(self, enabled: bool):
        if hasattr(self, "general_advanced_group"):
            self.general_advanced_group.setVisible(enabled)
        if hasattr(self, "memory_advanced_group"):
            self.memory_advanced_group.setVisible(enabled)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def accept(self):
        self._save_geometry()
        super().accept()

    def reject(self):
        self._save_geometry()
        super().reject()

    def hideEvent(self, event):
        self._save_geometry()
        super().hideEvent(event)

    def showEvent(self, event):
        self.setMaximumSize(
            max(self.minimumWidth(), self._available_geometry().width() - 24),
            max(self.minimumHeight(), self._available_geometry().height() - 24),
        )
        self.setGeometry(self._clamp_geometry_to_screen(self.geometry()))
        super().showEvent(event)

    def _available_geometry(self):
        screen = QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0, 0, 1280, 720)

    def _clamp_geometry_to_screen(self, geometry: QRect) -> QRect:
        available = self._available_geometry()
        margin = 12
        max_width = max(self.minimumWidth(), available.width() - margin * 2)
        max_height = max(self.minimumHeight(), available.height() - margin * 2)

        width = min(max(geometry.width(), self.minimumWidth()), max_width)
        height = min(max(geometry.height(), self.minimumHeight()), max_height)
        x = max(
            available.left() + margin,
            min(geometry.x(), available.right() - width - margin + 1),
        )
        y = max(
            available.top() + margin,
            min(geometry.y(), available.bottom() - height - margin + 1),
        )
        return QRect(x, y, width, height)

    def _center_default_geometry(self):
        available = self._available_geometry()
        width = min(720, max(self.minimumWidth(), available.width() - 80))
        height = min(560, max(self.minimumHeight(), available.height() - 80))
        x = available.left() + (available.width() - width) // 2
        y = available.top() + (available.height() - height) // 2
        self.setGeometry(QRect(x, y, width, height))

    def _save_geometry(self):
        geo = self.geometry()
        self._settings.setValue("llm_dialog/x", geo.x())
        self._settings.setValue("llm_dialog/y", geo.y())
        self._settings.setValue("llm_dialog/width", geo.width())
        self._settings.setValue("llm_dialog/height", geo.height())
        self._settings.setValue("llm_dialog/geometry_version", self.GEOMETRY_VERSION)
        self._settings.sync()

    def _restore_geometry(self):
        x = self._settings.value("llm_dialog/x", None)
        if x is None:
            self._center_default_geometry()
            self._has_saved_geometry = False
            return

        try:
            x = int(x)
            y = int(self._settings.value("llm_dialog/y", 100))
            w = int(self._settings.value("llm_dialog/width", 720))
            h = int(self._settings.value("llm_dialog/height", 560))
            version = int(self._settings.value("llm_dialog/geometry_version", 0))
        except (TypeError, ValueError):
            self._center_default_geometry()
            self._has_saved_geometry = False
            return

        if version < self.GEOMETRY_VERSION:
            w = min(w, 720)
            h = min(h, 560)

        self.setGeometry(self._clamp_geometry_to_screen(QRect(x, y, w, h)))
        self._has_saved_geometry = True

    @staticmethod
    def get_llm_config() -> dict:
        """读取持久化的 LLM 配置。"""
        return AppSettings.load_llm_settings()
