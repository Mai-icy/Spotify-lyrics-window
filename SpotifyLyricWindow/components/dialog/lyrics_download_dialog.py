#!/usr/bin/python
# -*- coding:utf-8 -*-
from functools import partial
from itertools import zip_longest

from PyQt6.QtCore import *
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *

from components.raw_ui import Ui_LyricsDownloadDialog
from components.dialog import WarningDialog
from components.work_thread import thread_manager
from common.api.lyric_api import CloudMusicWebApi, KugouApi, SpotifyApi, LrclibApi
from common.api.exceptions import NoneResultError, NetworkError, UserError
from common.temp_manage import TempFileManage
from common.logger import get_logger


logger = get_logger(__name__)


class _DownloadTask(QThread):
    """Only plain data/API calls cross into this thread, never dialog widgets."""
    result_ready = pyqtSignal(int, object, object)

    def __init__(self, request_id, work):
        super().__init__()
        self.request_id = request_id
        self.work = work

    def run(self):
        try:
            result = self.work()
        except Exception as exc:
            logger.exception("Lyrics download dialog request failed")
            self.result_ready.emit(self.request_id, None, str(exc))
        else:
            self.result_ready.emit(self.request_id, result, None)


class LyricsDownloadDialog(QDialog, Ui_LyricsDownloadDialog):
    download_lrc_signal = pyqtSignal(object)

    def __init__(self, parent=None):
        super(LyricsDownloadDialog, self).__init__(parent)
        self._request_id = 0
        self._original_request_id = 0
        self.setupUi(self)
        self.resize(640, 600)
        self.setMinimumSize(480, 480)
        # Generated forms cap buttons at 80 x 32, clipping longer translations.
        for button in (self.download_button, self.cancel_button, self.search_button):
            button.setMaximumSize(16777215, 16777215)
            button.setMinimumSize(max(80, button.fontMetrics().horizontalAdvance(button.text()) + 32),
                                  max(32, button.fontMetrics().height() + 18))
            button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._init_table_widget()
        self._init_signal()
        self._init_api()
        self._init_label()
        self.temp_file_manage = TempFileManage()

        self.warning_dialog = WarningDialog(self)

    def _init_label(self):
        """初始化标签"""
        self.image_label.setScaledContents(True)
        self.original_frame = QFrame(self)
        layout = QGridLayout(self.original_frame)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setVerticalSpacing(4)
        layout.setHorizontalSpacing(12)
        layout.setColumnStretch(1, 1)
        heading = QLabel(self.tr("原歌曲"), self.original_frame)
        heading.setProperty('role', 'section')
        layout.addWidget(heading, 0, 0, 1, 2)
        self.original_image_label = QLabel(self.original_frame)
        self.original_image_label.setObjectName('settingsCover')
        self.original_image_label.setFixedSize(64, 64)
        self.original_image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.original_image_label.setWordWrap(True)
        layout.addWidget(self.original_image_label, 1, 0, 3, 1)
        self.original_songname_label = QLabel(self.original_frame)
        self.original_singer_label = QLabel(self.original_frame)
        self.original_info_label = QLabel(self.original_frame)
        for row, label in enumerate((self.original_songname_label, self.original_singer_label,
                                     self.original_info_label), 1):
            layout.addWidget(label, row, 1)
        self.original_info_label.setProperty('role', 'muted')
        # 在生成的布局上方加入原歌曲信息，不改变搜索和下载控件。
        grid = self.lyricsdownload_gridLayout
        for index in reversed(range(grid.count())):
            row, column, row_span, column_span = grid.getItemPosition(index)
            item = grid.takeAt(index)
            grid.addItem(item, row + 1, column, row_span, column_span)
        grid.addWidget(self.original_frame, 0, 0, 1, 2)
        grid.setRowStretch(2, 1)
        self.original_frame.hide()

        self._detail_labels = (self.songname_label, self.singer_label, self.original_songname_label,
                               self.original_singer_label, self.original_info_label)
        for label in self._detail_labels:
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            label.setMinimumWidth(0)
            label.installEventFilter(self)

    def _set_label_text(self, label, text):
        """长文本省略显示，完整内容保留在提示中。"""
        label.setProperty('fullText', text)
        label.setToolTip(text)
        label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight,
                                                    max(0, label.contentsRect().width())))

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.FontChange) and watched in getattr(self, '_detail_labels', ()):
            self._set_label_text(watched, watched.property('fullText') or '')
        return super().eventFilter(watched, event)

    def set_original_track(self, track_id: str, title: str):
        """独立加载待匹配歌曲，搜索和候选封面请求不影响此信息。"""
        self._original_request_id += 1
        self.original_frame.setVisible(bool(track_id))
        self.original_image_label.clear()
        self.original_image_label.setText(self.tr("正在获取封面") if track_id else '')
        self._set_label_text(self.original_songname_label, title)
        self._set_label_text(self.original_singer_label, '')
        self._set_label_text(self.original_info_label, self.tr("正在获取歌曲信息") if track_id else '')
        if not track_id:
            return
        task = _DownloadTask(self._original_request_id,
                             partial(self._fetch_original, self.spotify_api, self.temp_file_manage, track_id))
        task.result_ready.connect(self._original_done, Qt.ConnectionType.QueuedConnection)
        thread_manager.add_thread(task)
        task.start()

    @staticmethod
    def _fetch_original(api, cache, track_id):
        try:
            image = cache.get_temp_image(track_id)
        except OSError:
            logger.exception("Cannot read original cover cache")
            image = None
        has_image = bool(image and image.getvalue())
        try:
            song = api.search_song_info(track_id, download_pic=not has_image, pic_size=64)
        except NetworkError:
            # 封面下载失败时，仍尝试保留用于比对的歌曲信息。
            if has_image:
                raise
            song = api.search_song_info(track_id)
        if not has_image:
            image = song.picBuffer
            if image and image.getvalue():
                try:
                    cache.save_temp_image(track_id, image)
                except OSError:
                    logger.exception("Cannot save original cover cache")
        return song, image

    @pyqtSlot(int, object, object)
    def _original_done(self, request_id, result, error):
        if request_id != self._original_request_id:
            return
        if error is not None:
            self._set_label_text(self.original_info_label, self.tr("原歌曲信息获取失败"))
            self.original_image_label.setText(self.tr("封面获取失败"))
            return
        song, image = result
        self._set_label_text(self.original_songname_label, song.songName)
        self._set_label_text(self.original_singer_label, song.singer)
        self._set_label_text(self.original_info_label,
                             f"{self.tr('时长')}: {song.duration or '—'}  ·  {self.tr('专辑')}: {song.album or '—'}")
        pix = QPixmap()
        if image and pix.loadFromData(image.getvalue()):
            self.original_image_label.setPixmap(pix.scaled(self.original_image_label.size(),
                                                          Qt.AspectRatioMode.KeepAspectRatio,
                                                          Qt.TransformationMode.SmoothTransformation))
        else:
            self.original_image_label.setText(self.tr("暂无封面"))

    def _init_signal(self):
        """初始化信号"""
        # 表格信号连接
        self.search_tableWidget.itemClicked.connect(self.result_click_event)
        self.search_tableWidget.itemDoubleClicked.connect(self.download_event)
        # 按钮信号连接
        self.search_button.clicked.connect(self.search_event)
        self.download_button.clicked.connect(self.download_event)
        self.cancel_button.clicked.connect(self.close)

    def _init_api(self):
        """初始化使用的歌词api"""
        self.kugou_api = KugouApi()
        self.cloud_api = CloudMusicWebApi()
        self.spotify_api = SpotifyApi()
        self.lrclib_api = LrclibApi()

    def _init_table_widget(self):
        """初始化表格属性"""
        self.search_tableWidget.horizontalHeader().setVisible(True)
        self.search_tableWidget.horizontalHeader().setHighlightSections(True)
        self.search_tableWidget.horizontalHeader().setSortIndicatorShown(False)
        self.search_tableWidget.horizontalHeader().setStretchLastSection(False)

        self.search_tableWidget.verticalHeader().setVisible(False)
        self.search_tableWidget.setShowGrid(False)
        self.search_tableWidget.setWordWrap(False)

        # 设置表头的默认对齐方式
        self.search_tableWidget.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)

        # 设置垂直表头的固定大小
        self.search_tableWidget.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.search_tableWidget.verticalHeader().setDefaultSectionSize(47)
        self.search_tableWidget.horizontalHeader().setMinimumHeight(36)  # 表头高度

        # 设置选择模式和行为
        self.search_tableWidget.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.search_tableWidget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.search_tableWidget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        # 设置列数
        self.search_tableWidget.setColumnCount(5)

        # 设置表头列宽自动拉伸
        self.search_tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        # 设置指定列宽固定
        self.search_tableWidget.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.search_tableWidget.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        # self.setColumnWidth(0, 380)  # 设置指定列宽
        metrics = self.search_tableWidget.horizontalHeader().fontMetrics()
        self.search_tableWidget.setColumnWidth(2, max(55, metrics.horizontalAdvance(self.tr('时长')) + 16))
        self.search_tableWidget.setColumnWidth(3, max(metrics.horizontalAdvance('LRCLIB'),
                                                     metrics.horizontalAdvance(self.tr('来源'))) + 16)

        self.setAcceptDrops(True)
        self.search_tableWidget.setAcceptDrops(True)  # 允许文件拖入

        column_text_list = [self.tr('曲名'), self.tr('歌手'), self.tr('时长'), self.tr('来源'), self.tr('id')]
        for column in range(5):
            item = QTableWidgetItem()
            item.setText(column_text_list[column])
            self.search_tableWidget.setHorizontalHeaderItem(column, item)
        self.search_tableWidget.hideColumn(4)

    def search_event(self, *_):
        """在主线程读取输入和更新界面，只将网络查询交给后台。"""
        keyword = self.search_lineEdit.text()
        self.search_tableWidget.setRowCount(0)
        self.image_label.clear()
        self._set_detail_label((self.tr("正在搜索相关歌词，请稍后"), ""))
        self._set_controls_enabled(False)
        self.warning_dialog.hide()
        apis = {"kugou": self.kugou_api, "cloud": self.cloud_api, "lrclib": self.lrclib_api}
        self._start_request(partial(self._search_sources, keyword, apis), self._search_done)

    @staticmethod
    def _search_sources(keyword, apis):
        results, errors = {}, []
        for name, api in apis.items():
            try:
                results[name] = api.search_song_id(keyword)
            except NoneResultError:
                results[name] = []
            except (NetworkError, UserError) as exc:
                results[name] = []
                errors.append(f"{name}: {QCoreApplication.translate('Errors', str(exc))}")
        rows = []
        sources = ("kugou", "cloud", "lrclib")
        for group in zip_longest(*(results[name] for name in sources)):
            for name, data in zip(sources, group):
                if data is not None:
                    rows.append((data.songName, data.singer, data.duration, name, data.idOrMd5))
        return rows, errors

    @pyqtSlot(int, object, object)
    def _search_done(self, request_id, result, error):
        if request_id != self._request_id:
            return
        self._set_controls_enabled(True)
        if error is not None:
            self._set_detail_label((self.tr("搜索失败"), self.tr(error)))
            return
        rows, errors = result
        self._load_result_table_widget(rows)
        self.download_button.setEnabled(bool(rows))
        message = self.tr("请在上方选择") if rows else self.tr("搜索词无结果")
        self._set_detail_label((message, "; ".join(errors)))

    def result_click_event(self, item):
        """主线程快照选中行，旧封面请求不能覆盖新选择。"""
        row = item.row()
        title = self.search_tableWidget.item(row, 0).text()
        singer = self.search_tableWidget.item(row, 1).text()
        source = self.search_tableWidget.item(row, 3).text()
        track_id = self.search_tableWidget.item(row, 4).text()
        self._set_detail_label((title, singer))
        self.image_label.clear()
        self._request_id += 1
        if source == "lrclib":
            self.image_label.setText(self.tr("暂无封面"))
            return
        try:
            image = self.temp_file_manage.get_temp_image(track_id)
        except OSError:
            logger.exception("Cannot read cover cache")
            image = None
        if image and image.getvalue():
            self._show_image(image.getvalue())
            return
        self._start_request(partial(self._fetch_cover, self._source_api(source), track_id), self._cover_done)

    @staticmethod
    def _fetch_cover(api, track_id):
        data = api.search_song_info(track_id, download_pic=True, pic_size=64)
        return track_id, data.picBuffer

    @pyqtSlot(int, object, object)
    def _cover_done(self, request_id, result, error):
        if request_id != self._request_id:
            return
        if error is not None:
            self.image_label.setText(self.tr("封面获取失败"))
            return
        track_id, image = result
        if image and image.getvalue():
            try:
                self.temp_file_manage.save_temp_image(track_id, image)
            except OSError:
                logger.exception("Cannot save cover cache")
            self._show_image(image.getvalue())

    def _show_image(self, data):
        pix = QPixmap()
        pix.loadFromData(data)
        self.image_label.setPixmap(pix)

    def _source_api(self, source):
        return {"kugou": self.kugou_api, "cloud": self.cloud_api, "lrclib": self.lrclib_api}[source]

    def download_event(self, item=None):
        """下载歌词事件"""
        if item is None or isinstance(item, bool):
            item = self.search_tableWidget.currentItem()

        if not item:
            return
        track_id_or_md5 = self.search_tableWidget.item(item.row(), 4).text()
        api = self.search_tableWidget.item(item.row(), 3).text()
        self._set_controls_enabled(False)
        self.warning_dialog.hide()
        self._start_request(partial(self._source_api(api).fetch_song_lyric, track_id_or_md5), self._download_done)

    @pyqtSlot(int, object, object)
    def _download_done(self, request_id, lrc, error):
        if request_id != self._request_id:
            return
        self._set_controls_enabled(True)
        if error is not None:
            self.warning_dialog.set_text(self.tr(error))
            self.warning_dialog.show()
            return
        self.download_lrc_signal.emit(lrc)
        self.close()

    def _start_request(self, work, callback):
        self._request_id += 1
        task = _DownloadTask(self._request_id, work)
        task.result_ready.connect(callback, Qt.ConnectionType.QueuedConnection)
        thread_manager.add_thread(task)
        task.start()

    def _set_controls_enabled(self, enabled):
        self.search_tableWidget.setEnabled(enabled)
        self.search_button.setEnabled(enabled)
        self.search_lineEdit.setEnabled(enabled)
        self.download_button.setEnabled(enabled and self.search_tableWidget.rowCount() > 0)

    def hideEvent(self, event):
        # Closing settings may hide/delete this dialog while a request is in
        # flight. Queued QObject slots auto-disconnect on deletion; a reusable
        # hidden dialog additionally invalidates results from its old session.
        self._request_id += 1
        self._original_request_id += 1
        super().hideEvent(event)

    def showEvent(self, event):
        self._set_controls_enabled(True)
        super().showEvent(event)

    def _set_detail_label(self, texts):
        """更新候选歌曲或搜索状态。"""
        self._set_label_text(self.songname_label, texts[0])
        self._set_label_text(self.singer_label, texts[1])

    def _load_result_table_widget(self, result_data):
        """设置搜索结果到表格，利于非主线程控制"""
        self.search_tableWidget.setRowCount(len(result_data))
        for outer_index, outer_data in enumerate(result_data):
            for inner_index, inner_data in enumerate(outer_data):
                item = QTableWidgetItem()
                item.setText(str(inner_data))
                item.setToolTip(str(inner_data))
                self.search_tableWidget.setItem(outer_index, inner_index, item)
