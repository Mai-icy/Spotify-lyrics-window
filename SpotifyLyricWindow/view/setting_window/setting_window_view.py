#!/usr/bin/python
# -*- coding:utf-8 -*-

from PyQt6 import QtGui
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *

from common.config import Config
from common.logger import get_logger
from components.widget.mask_widget import MaskWidget
from components.settings_ui import Ui_SettingsWindow, ASSET_PATH, scroll_page
from view.setting_page.lyric_setting_page import LyricPage
from view.setting_page.hotkey_setting_page import HotkeysPage
from view.setting_page.common_setting_page import CommonPage
from view.setting_page.lyrics_manage_page import LyricsManagePage


logger = get_logger(__name__)


class SettingWindow(QWidget, Ui_SettingsWindow):
    close_signal = pyqtSignal(object)

    def __init__(self, parent=None, *, lyric_window=None):
        super(SettingWindow, self).__init__(parent)
        self.lyric_window = lyric_window
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)  # 在关闭的时候删除对象
        self.setupUi(self)

        self._init_page()
        self._init_signal()
        self._init_style_sheet()
        self.page_listWidget.setCurrentRow(0)
        self._now_playing_track = None
        self.now_playing_timer = QTimer(self)
        self.now_playing_timer.setInterval(500)
        self.now_playing_timer.timeout.connect(self._refresh_now_playing)
        for field in (self.now_playing_title_label, self.now_playing_artist_label):
            field.installEventFilter(self)

    def _init_page(self):
        """初始化设置页面"""
        self.mask_ = MaskWidget(self)

        self.common_page = CommonPage(lyric_window=self.lyric_window, setting_window=self)
        self.lyric_page = LyricPage(lyric_window=self.lyric_window, setting_window=self)
        self.hotkeys_page = HotkeysPage(self)
        self.lyric_manage_page = LyricsManagePage(setting_window=self)

        self.page_stackedWidget.addWidget(scroll_page(self.common_page))
        self.page_stackedWidget.addWidget(scroll_page(self.hotkeys_page))
        self.page_stackedWidget.addWidget(scroll_page(self.lyric_page))
        self.page_stackedWidget.addWidget(self.lyric_manage_page)

    def _init_signal(self):
        """初始化信号"""
        self.page_listWidget.currentRowChanged.connect(self.page_change_event)
        self.now_playing_button.clicked.connect(self._locate_now_playing)
        self.lyric_manage_page.set_cover_pixmap_signal.connect(
            self._now_playing_cover_ready, Qt.ConnectionType.QueuedConnection)
        # 等 Qt 更新系统调色板后再应用主题；窗口销毁时自动断开连接。
        QApplication.styleHints().colorSchemeChanged.connect(
            self._system_theme_event, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _system_theme_event(self):
        if Config.CommonConfig.settings_theme == 'system':
            self._init_style_sheet()

    def _init_style_sheet(self):
        dark = Config.CommonConfig.settings_theme == 'dark'
        if Config.CommonConfig.settings_theme == 'system':
            dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        # 只设置当前窗口的调色板，子对话框继承；不影响桌面歌词或 QApplication。
        palette = QPalette(QApplication.palette())
        colors = {
            QPalette.ColorRole.Window: ('#f7f8fa', '#1e1e1e'),
            QPalette.ColorRole.Base: ('#ffffff', '#252526'),
            QPalette.ColorRole.AlternateBase: ('#f4f8f5', '#2a2a2a'),
            QPalette.ColorRole.Text: ('#283b39', '#cccccc'),
            QPalette.ColorRole.WindowText: ('#283b39', '#cccccc'),
            QPalette.ColorRole.Button: ('#ffffff', '#333333'),
            QPalette.ColorRole.ButtonText: ('#41584e', '#dddddd'),
            QPalette.ColorRole.Highlight: ('#d5e8de', '#264f78'),
            QPalette.ColorRole.HighlightedText: ('#183c32', '#e4effa'),
            QPalette.ColorRole.Link: ('#16775f', '#75beff'),
            QPalette.ColorRole.PlaceholderText: ('#74817d', '#909090'),
        }
        for role, values in colors.items():
            palette.setColor(role, QColor(values[int(dark)]))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            palette.setColor(QPalette.ColorGroup.Disabled, role, QColor('#777777' if dark else '#9aa69f'))
        with (ASSET_PATH / 'settings.qss').open(encoding='utf-8') as f:
            style_sheet = f.read().replace('@assets', ASSET_PATH.as_posix())
        if dark:
            with (ASSET_PATH / 'settings-dark.qss').open(encoding='utf-8') as f:
                style_sheet += '\n' + f.read().replace('@assets', ASSET_PATH.as_posix())
        self.setStyleSheet(style_sheet)
        self.ensurePolished()
        self.setPalette(palette)

    def page_change_event(self, index):
        if not 0 <= index < self.page_stackedWidget.count():
            return
        descriptions = (
            self.tr('管理窗口行为、歌词同步和 Spotify 连接。'),
            self.tr('不用离开当前应用，也能轻松控制歌词。'),
            self.tr('调整方向、字体与配色，找到舒服的阅读方式。'),
            self.tr('浏览、编辑与整理已经下载的歌词。'),
        )
        self.page_stackedWidget.setCurrentIndex(index)
        self.page_title.setText(self.page_listWidget.item(index).text())
        self.page_description.setText(descriptions[index])

    def page_click_event(self, item: QListWidgetItem):
        """切换配置页面"""
        index = self.page_listWidget.row(item)
        self.page_listWidget.setCurrentRow(index)

    def _refresh_now_playing(self):
        """只读取已有的歌曲快照，不在 UI 线程查询媒体会话或 Spotify API。"""
        if not self.isVisible() or self.lyric_window is None:
            return
        track = self.lyric_window.current_track
        track_id, title, artist = track
        editing = not self.lyric_manage_page.lyrics_plainTextEdit.isReadOnly()
        self.now_playing_button.setEnabled(bool(track_id) and not editing)
        hint = self.tr('请先完成或取消歌词编辑') if editing else self.tr('在歌词管理中定位当前歌曲')
        self.now_playing_button.setToolTip('\n'.join(text for text in (title, artist, hint) if text))
        status = self.tr('已暂停') if self.lyric_window.lrc_player.is_pause else self.tr('播放中')
        self.now_playing_status_label.setText(status if title else '')
        if track == self._now_playing_track:
            return
        self._now_playing_track = track
        for field, text in ((self.now_playing_title_label, title or self.tr('暂无播放')),
                            (self.now_playing_artist_label, artist)):
            field.setProperty('fullText', text)
            field.setToolTip(text)
            self._elide_now_playing(field)
        self.now_playing_button.setAccessibleName(f"{self.tr('正在播放')}：{title} - {artist}")
        self.now_playing_cover_label.clear()
        self.now_playing_cover_label.setText('♪')
        if track_id:
            try:
                image = self.lyric_window.temp_manage.get_temp_image(track_id)
            except OSError:
                logger.exception('读取正在播放封面缓存失败')
                image = None
            if image and image.getvalue():
                self._now_playing_cover_ready(track_id, image)
            elif track_id != self.lyric_manage_page._current_cover_track_id:
                self.lyric_manage_page.fetch_cover_event(track_id)

    def _elide_now_playing(self, field):
        field.setText(field.fontMetrics().elidedText(field.property('fullText') or '',
                                                    Qt.TextElideMode.ElideRight, field.contentsRect().width()))

    def eventFilter(self, watched, event):
        if (event.type() in (QEvent.Type.Resize, QEvent.Type.FontChange)
                and watched in (self.now_playing_title_label, self.now_playing_artist_label)):
            self._elide_now_playing(watched)
        return super().eventFilter(watched, event)

    @pyqtSlot(str, object)
    def _now_playing_cover_ready(self, track_id, image):
        if not self.isVisible() or not self._now_playing_track or track_id != self._now_playing_track[0]:
            return
        pix = QPixmap()
        if image and pix.loadFromData(image.getvalue()):
            self.now_playing_cover_label.setPixmap(pix.scaled(
                self.now_playing_cover_label.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def _locate_now_playing(self):
        page = self.lyric_manage_page
        if not self._now_playing_track or not page.lyrics_plainTextEdit.isReadOnly():
            return
        self.page_listWidget.setCurrentRow(3)
        page.filter_lineEdit.clear()
        for item in page.lyrics_file_items:
            if item.track_id == self._now_playing_track[0]:
                page.lyrics_listWidget.setCurrentItem(item)
                page.lyrics_listWidget.scrollToItem(item)
                page.click_file_item_event(item)
                break

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_now_playing()
        self.now_playing_timer.start()

    def hideEvent(self, event):
        self.now_playing_timer.stop()
        self._now_playing_track = None
        super().hideEvent(event)

    def set_always_front(self, flag: bool):
        """
        设置窗口是否在最上层

        :param flag: True 为 在最上层
        """
        if not self.isHidden():
            self.hide()
            if flag:
                self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
            else:
                self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)

            self.show()
        else:
            if flag:
                self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
            else:
                self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)

    def show(self) -> None:
        # 载入配置
        self.lyric_page.load_config()
        self.hotkeys_page.load_config()
        self.common_page.load_config()

        self.lyric_manage_page.load_lyrics_file()

        self.lyric_window.set_hotkey_enable(False)

        super(SettingWindow, self).show()

    def closeEvent(self, a0: QtGui.QCloseEvent) -> None:
        """关闭设置窗口"""
        # 歌词窗口 配置 始终和配置同步 快捷键需要先被关闭再打开
        self.lyric_window.set_hotkey_enable(True)
        # 保存配置
        Config.save_config()

        super(SettingWindow, self).closeEvent(a0)


if __name__ == "__main__":
    import sys

    app = QApplication(sys.argv)
    myWin = SettingWindow()
    myWin.show()
    sys.exit(app.exec())
