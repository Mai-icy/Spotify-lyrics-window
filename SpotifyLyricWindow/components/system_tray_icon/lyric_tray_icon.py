#!/usr/bin/python
# -*- coding:utf-8 -*-
from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *


class LyricsTrayIcon(QtWidgets.QSystemTrayIcon):
    def __init__(self, MainWindow, parent=None):
        super(LyricsTrayIcon, self).__init__(parent)
        self.main_window = MainWindow
        self._createMenu()
        self.activated.connect(self.clicked)

    def _createMenu(self):
        self.menu = QtWidgets.QMenu()

        self.showAction = QtGui.QAction(self.tr("显示歌词(&S)"), self, triggered=self.main_window.show)
        self.hideAction = QtGui.QAction(self.tr("隐藏歌词(&S)"), self, triggered=self.main_window.hide)
        self.hideAction.setVisible(False)
        self.lockAction = QtGui.QAction(self.tr("锁定歌词(&L)"), self, triggered=self.toggle_lock)
        self.calibrateAction = QtGui.QAction(self.tr("校准歌词进度(&C)"), self, triggered=self.calibrate_lyrics)
        self.settingsAction = QtGui.QAction(self.tr("设置(&P)"), self, triggered=self.show_settings)
        self.quitAction = QtGui.QAction(self.tr("退出(&X)"), self, triggered=self.quit)
        self.menu.addAction(self.showAction)
        self.menu.addAction(self.hideAction)
        self.menu.addAction(self.lockAction)
        self.menu.addAction(self.calibrateAction)
        self.menu.addAction(self.settingsAction)
        self.menu.addSeparator()
        self.menu.addAction(self.quitAction)
        self.menu.aboutToShow.connect(self._update_menu)
        self.setContextMenu(self.menu)

        self.setIcon(QtGui.QIcon(u":/pic/images/LyricsIcon.png"))

    def _update_menu(self):
        """打开菜单时同步歌词窗口状态，不改变原有显示快捷键的行为。"""
        visible = self.main_window.isVisible()
        self.showAction.setVisible(not visible)
        self.hideAction.setVisible(visible)
        self.lockAction.setText(self.tr("解锁歌词(&L)") if self.main_window._is_locked
                                else self.tr("锁定歌词(&L)"))

    def toggle_lock(self):
        # 横竖排切换会重建按钮，触发时再获取当前控件。
        self.main_window.lock_button.clicked.emit(False)
        self._update_menu()

    def calibrate_lyrics(self):
        self.main_window.calibrate_button.clicked.emit(False)

    def clicked(self, reason):
        """1 right click, 2 double left click，3 left click，4 middle click"""
        if reason == 2:
            self.main_window.show()

    def show_settings(self):
        self.main_window.settings_button.clicked.emit(True)

    def quit(self):
        self.main_window.close()
        # QtWidgets.qApp.quit()
        QtCore.QCoreApplication.exit(0)
