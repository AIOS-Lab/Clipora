from pathlib import Path


def stylesheet(dark):
    arrow = Path(__file__).with_name('chevron.svg').as_posix()
    shell, surface, field, border, text, muted, active, accent, ink = (
        ('#171b20', '#20252b', '#272e35', '#374049', '#e2e8ec', '#a1afb9', '#203e39', '#64d7b6', '#10231e')
        if dark else
        ('#f1f4f6', '#ffffff', '#f6f8fa', '#dce3e8', '#202d37', '#61707c', '#e2f4ef', '#08765e', '#ffffff')
    )
    return f'''
    QWidget {{color:{text};font-family:'Microsoft YaHei UI';font-size:12px;selection-background-color:{accent};selection-color:{ink};}}
    QWidget#workspace {{background:{shell};}}
    QFrame#surface {{background:{surface};border:1px solid {border};border-radius:12px;}}
    QFrame#settingsCard, QWidget[analysisCard="true"] {{background:{surface};border:1px solid {border};border-radius:8px;}}
    QLabel#brand {{font-size:15px;font-weight:600;}}
    QLabel#navSection {{font-size:11px;color:{muted};padding:12px 0 3px 11px;}}
    QLabel#heading {{font-size:17px;font-weight:600;}}
    QLabel#indicator {{font-size:11px;color:{accent};}}
    QLabel[role="muted"], QLabel[role="fieldTitle"] {{color:{muted};font-size:11px;}}
    QLabel[role="sectionTitle"] {{font-size:12px;font-weight:600;}}
    QPushButton {{background:{surface};border:1px solid {border};border-radius:5px;padding:4px 10px;min-height:18px;}}
    QPushButton:hover {{background:{field};border-color:{accent};}}
    QPushButton:pressed, QPushButton:checked {{background:{active};}}
    QPushButton:focus {{border-color:{accent};}}
    QPushButton[nav="true"] {{background:transparent;text-align:left;padding:6px 10px;border:1px solid transparent;border-radius:5px;}}
    QPushButton[nav="true"]:hover {{background:{surface};}}
    QTabBar::tab:focus {{color:{accent};}}
    QCheckBox:hover {{color:{accent};}}
    QPushButton[nav="true"]:checked {{background:{active};color:{accent};font-weight:600;}}
    QPushButton[nav="true"]:focus:!checked {{border-color:{muted};}}
    QPushButton[accent="true"] {{background:{accent};color:{ink};border-color:{accent};font-weight:600;padding:4px 14px;}}
    QPushButton[accent="true"]:hover {{background:{'#80e7ca' if dark else '#04634e'};}}
    QPushButton:disabled, QPushButton[accent="true"]:disabled {{background:{field};color:{muted};border-color:{border};}}
    QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit, QTextBrowser {{background:{field};color:{text};border:1px solid {border};border-radius:5px;padding:4px 8px;}}
    QFrame#releaseCard {{background:{field};border:1px solid {border};border-radius:8px;}}
    QPushButton[link="true"], QPushButton[secondary="true"], QPushButton#moreHistory {{background:transparent;color:{muted};border:1px solid transparent;padding:3px 6px;}}
    QPushButton[link="true"]:hover, QPushButton[link="true"]:focus, QPushButton[secondary="true"]:hover, QPushButton[secondary="true"]:focus, QPushButton#moreHistory:hover, QPushButton#moreHistory:focus {{background:{active};color:{accent};}}
    QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QPlainTextEdit:focus,QSpinBox:focus {{border-color:{accent};}}
    QComboBox::drop-down {{border:none;width:22px;}}
    QComboBox::down-arrow {{image:url("{arrow}");width:11px;height:11px;}}
    QComboBox:editable QLineEdit {{border:none;background:transparent;padding:0;}}
    QTextEdit#originalPreview {{font-size:12px;padding:12px;border:1px solid transparent;background:{field};border-radius:7px;}}
    QPushButton#removeEntry:hover {{color:{'#ffaaaa' if dark else '#b32828'};background:{'#492e32' if dark else '#fbeaec'};}}
    QCheckBox {{spacing:6px;}}
    QCheckBox::indicator {{width:13px;height:13px;}}
    QFrame#settingsCard QCheckBox {{min-height:22px;}}
    QSpinBox::up-button, QSpinBox::down-button {{width:21px;border:none;background:transparent;}}
    QSpinBox::down-arrow {{image:url("{arrow}");width:11px;height:11px;}}
    QSpinBox::up-arrow {{image:url("{Path(arrow).with_name('chevron-up.svg').as_posix()}");width:11px;height:11px;}}
    QPushButton#repositoryLink, QPushButton#websiteLink {{font-size:11px;padding:4px 2px;}}
    QComboBox QAbstractItemView {{background:{surface};color:{text};selection-background-color:{active};selection-color:{text};}}
    QTabWidget::pane {{border:0;border-top:1px solid {border};background:{surface};}}
    QTabWidget::tab-bar {{left:0px;}}
    QTabBar {{qproperty-drawBase:0;}}
    QTabBar::tab {{padding:6px 3px 8px;background:transparent;color:{muted};border-bottom:2px solid transparent;margin-right:18px;}}
    QTabBar::tab:selected {{border-bottom-color:{accent};color:{accent};font-weight:600;}}
    QTabBar::tab:hover {{color:{text};}}
    QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget, QListWidget, QDialog {{background:{surface};border:none;}}
    QListWidget::item {{padding:4px;}}
    QListWidget::item:selected {{background:{active};color:{text};border-radius:4px;}}
    QSplitter::handle {{background:{surface};}}
    QScrollBar:vertical {{background:transparent;width:6px;margin:0;}}
    QScrollBar::handle:vertical {{background:{'#46515b' if dark else '#c8d3da'};min-height:28px;border-radius:3px;}}
    QScrollBar::handle:vertical:hover {{background:{muted};}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent;}}
    QToolTip {{background:{surface};color:{text};border:1px solid {border};padding:5px;}}
    '''
