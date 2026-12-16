from pathlib import Path

FONT_FAMILY = (
    '-apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", '
    '"Microsoft YaHei", "Segoe UI", Roboto, sans-serif'
)


def stylesheet(dark):
    arrow = Path(__file__).with_name('chevron.svg').as_posix()
    shell, surface, field, border, text, muted, active, accent, ink, input_bg = (
        ('#111214', '#18191c', '#20252b', '#2c2d31', '#f4f4f5', '#a1a1aa', '#26272b', '#2dd4bf', '#111214', '#141518')
        if dark else
        ('#F7F8FA', '#ffffff', '#F6F8FA', '#EAECEF', '#252a30', '#5c6166', '#EAF0F6', '#0d9488', '#ffffff', '#ffffff')
    )
    return f'''
    QWidget {{color:{text};font-family:{FONT_FAMILY};font-size:13px;line-height:1.6;selection-background-color:{accent};selection-color:{ink};}}
    QWidget#workspace {{background:{shell};}}
    QFrame#surface {{background:{surface};border:0.5px solid {border};border-radius:10px;}}
    QFrame#settingsCard {{background:{surface};border:0.5px solid {border};border-radius:10px;}}
    QWidget#analysisRow {{border-bottom:0.5px solid {border};}}
    QWidget#detailRow {{border-bottom:0.5px solid {border};}}
    QLabel#statusLine {{color:{muted};font-size:12px;}}
    QLabel#kbdHint {{color:{muted};font-size:12px;padding:0 2px;}}
    QLabel#brand {{font-size:14px;font-weight:600;}}
    QLabel#navSection {{font-size:12px;color:{muted};padding:12px 0 3px 11px;}}
    QLabel#heading {{font-size:16px;font-weight:600;}}
    QLabel#indicator {{font-size:12px;color:{accent};}}
    QLabel[role="muted"], QLabel[role="fieldTitle"] {{color:{muted};font-size:12px;}}
    QLabel[role="analysisValue"] {{color:{text};font-size:13px;}}
    QLabel[role="sectionTitle"] {{font-size:12px;font-weight:600;}}
    QPushButton {{background:{surface};border:0.5px solid {border};border-radius:16px;padding:5px 15px;font-weight:500;}}
    QPushButton:hover {{background:{active};border-color:{accent};color:{accent};}}
    QPushButton:pressed, QPushButton:checked {{background:{active};}}
    QPushButton:focus {{border-color:{accent};}}
    QPushButton[nav="true"] {{background:transparent;text-align:left;padding:6px 10px;border:1px solid transparent;border-radius:6px;}}
    QPushButton[nav="true"]:hover {{background:{surface};}}
    QTabBar::tab:focus {{color:{accent};}}
    QCheckBox:hover {{color:{accent};}}
    QPushButton[nav="true"]:checked {{background:{active};color:{accent};font-weight:600;}}
    QPushButton[nav="true"]:focus:!checked {{border-color:{muted};}}
    QPushButton[accent="true"] {{background:{accent};color:{ink};border-color:{accent};font-weight:500;padding:4px 15px;}}
    QPushButton[accent="true"]:hover {{background:{'#5eead4' if dark else '#0b7d72'};}}
    QPushButton:disabled, QPushButton[accent="true"]:disabled {{background:{field};color:{muted};border-color:{border};}}
    QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit, QTextBrowser {{background:{input_bg};color:{text};border:0.5px solid {border};border-radius:16px;padding:5px 11px;}}
    QFrame#releaseCard {{background:{field};border:0.5px solid {border};border-radius:10px;}}
    QPushButton[link="true"], QPushButton[secondary="true"], QPushButton#moreHistory {{background:{field};color:{muted};border:1px solid transparent;padding:3px 6px;}}
    QPushButton[link="true"]:hover, QPushButton[link="true"]:focus, QPushButton[secondary="true"]:hover, QPushButton[secondary="true"]:focus, QPushButton#moreHistory:hover, QPushButton#moreHistory:focus {{background:{active};color:{accent};}}
    QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QPlainTextEdit:focus,QSpinBox:focus {{border-color:{accent};}}
    QComboBox::drop-down {{border:none;width:22px;}}
    QComboBox::down-arrow {{image:url("{arrow}");width:11px;height:11px;}}
    QComboBox:editable QLineEdit {{border:none;background:transparent;padding:0;}}
    QTextEdit#originalPreview {{font-size:13px;padding:12px;border:1px solid transparent;background:{field};border-radius:10px;}}
    QLabel#emptyState, QLabel#analysisEmptyState {{color:{muted};padding:24px;}}
    QLabel#imagePreview {{border:0.5px solid {border};background:{field};padding:12px;border-radius:6px;}}
    QLabel#dataSummary {{color:{text};background:{field};border:0.5px solid {border};border-radius:6px;padding:10px;}}
    QPushButton#removeEntry:hover {{color:{'#ffaaaa' if dark else '#b32828'};background:{'#492e32' if dark else '#fbeaec'};}}
    QCheckBox {{spacing:6px;}}
    QCheckBox::indicator {{width:14px;height:14px;border-radius:4px;}}
    QFrame#settingsCard QCheckBox {{min-height:22px;}}
    QSpinBox::up-button, QSpinBox::down-button {{width:21px;border:none;background:transparent;}}
    QSpinBox::down-arrow {{image:url("{arrow}");width:11px;height:11px;}}
    QSpinBox::up-arrow {{image:url("{Path(arrow).with_name('chevron-up.svg').as_posix()}");width:11px;height:11px;}}
    QPushButton#repositoryLink, QPushButton#websiteLink {{font-size:12px;padding:4px 2px;}}
    QComboBox QAbstractItemView {{background:{surface};color:{text};selection-background-color:{active};selection-color:{text};}}
    QTabWidget::pane {{border:0;border-top:0.5px solid {border};background:{surface};}}
    QTabWidget::tab-bar {{left:0px;}}
    QTabBar {{qproperty-drawBase:0;}}
    QTabBar::tab {{padding:6px 3px 8px;background:transparent;color:{muted};border-bottom:2px solid transparent;margin-right:18px;}}
    QTabBar::tab:selected {{border-bottom-color:{accent};color:{accent};font-weight:600;}}
    QTabBar::tab:hover {{color:{text};}}
    QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget, QListWidget, QDialog {{background:{surface};border:none;}}
    QListWidget::item {{padding:4px;}}
    QListWidget::item:selected {{background:{active};color:{text};border-radius:6px;}}
    QSplitter::handle {{background:{surface};}}
    QScrollBar:vertical {{background:transparent;width:6px;margin:0;}}
    QScrollBar::handle:vertical {{background:{'#46515b' if dark else '#c8d3da'};min-height:28px;border-radius:3px;}}
    QScrollBar::handle:vertical:hover {{background:{muted};}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent;}}
    QToolTip {{background:{surface};color:{text};border:0.5px solid {border};padding:6px;border-radius:6px;}}
    '''
