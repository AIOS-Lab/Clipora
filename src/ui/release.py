import json
import re

from PyQt6.QtCore import Qt, QUrl, QTimer
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton

from core.release import LATEST, RELEASES, VERSION
from ui.brand import NAME


def external_link(text, url, name):
    button = QPushButton(text)
    button.setObjectName(name)
    button.setProperty('link', True)
    button.setToolTip(url)
    button.setAccessibleDescription(url)
    button.setCursor(Qt.CursorShape.PointingHandCursor)

    def open_page():
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.information(button, '无法打开浏览器', f'请在浏览器中打开\n{url}')

    button.clicked.connect(open_page)
    return button


def update_message(status, body):
    if status == 404:
        return '未找到公开的正式版，可在版本记录中查看候选版。'
    if status in (403, 429):
        return 'GitHub 暂时限制了访问，请稍后重试。'
    if status != 200:
        return '检查失败，请检查网络连接或打开版本记录。'
    try:
        data = json.loads(body)
        tag = data['tag_name']
        if data.get('prerelease') or data.get('draft') or not re.fullmatch(r'v?\d{1,5}\.\d{1,5}\.\d{1,5}', tag):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        return '无法识别版本信息，请打开版本记录查看。'
    latest = tuple(map(int, tag.removeprefix('v').split('.')))
    local = tuple(map(int, VERSION.partition('-')[0].split('.')))
    if latest > local or (latest == local and '-' in VERSION):
        return f'发现新版本 {tag}，请打开版本记录下载。'
    return f'暂无更新。最新正式版为 {tag}。'


def add_release_controls(card):
    row = QHBoxLayout()
    row.setSpacing(12)
    version = QLabel(f'{NAME}   v{VERSION}')
    version.setObjectName('currentVersion')
    version.setProperty('role', 'sectionTitle')
    row.addWidget(version, 1)
    row.addWidget(external_link('版本记录', RELEASES, 'releasesLink'))
    check = QPushButton('检查更新')
    check.setObjectName('checkUpdates')
    row.addWidget(check)
    card.addLayout(row)
    status = QLabel('手动查询 GitHub 最新正式版，下载和安装由你决定。')
    status.setObjectName('updateStatus')
    status.setWordWrap(True)
    status.setProperty('role', 'muted')
    card.addWidget(status)

    def start():
        check.setEnabled(False)
        status.setText('正在查询 GitHub…')
        network = QNetworkAccessManager(check)
        request = QNetworkRequest(QUrl(LATEST))
        request.setRawHeader(b'User-Agent', b'Clipora')
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
        reply = network.get(request)
        timeout = QTimer(network)
        timeout.setSingleShot(True)
        timeout.timeout.connect(reply.abort)

        def finished():
            timeout.stop()
            code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            status.setText(update_message(code, bytes(reply.readAll()) if code == 200 else b''))
            check.setEnabled(True)
            network.deleteLater()

        reply.finished.connect(finished)
        timeout.start(10000)

    check.clicked.connect(start)
