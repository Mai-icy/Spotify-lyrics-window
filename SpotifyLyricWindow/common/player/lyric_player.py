#!/usr/bin/python
# -*- coding:utf-8 -*-
import sys
import threading
import time
import weakref

from common.api import SpotifyUserApi
from common.lyric import LyricFileManage
from common.typing import LrcFile, TransType


class LrcPlayer:
    def __init__(self, output_func):
        self.output_func = output_func  # 输出歌词函数  可设置为print利于测试
        self.lyric_file_manage = LyricFileManage()
        self.timer_start_value: int = int(time.time() * 1000)  # 计时器实现原理，当前时间减去开始时间

        # 播放相关属性
        self.track_id = ""
        self.duration = float('inf')
        self.is_pause = False
        self.trans_mode = TransType.NON
        self.preferred_trans_mode = TransType.NON  # 用户偏好，不随当前歌曲可用翻译变化

        # 歌词相关属性
        self.track_offset = 0
        self.global_offset = 0
        self.lrc_file = LrcFile()

        self.play_done_event_func = None

        self.thread_play_lrc = LyricThread(self)
        self.thread_play_lrc.start()

    def close(self, timeout: float = 1.0):
        self.thread_play_lrc.terminate()
        self.thread_play_lrc.join(timeout=timeout)

    def get_time(self) -> int:
        """获取播放进度"""
        return int(time.time() * 1000) - self.timer_start_value + self.track_offset + self.global_offset

    def set_pause(self, flag: bool):
        """设置歌词播放是否暂停"""
        self.is_pause = flag
        if not flag:
            self.thread_play_lrc.reset_position()

    def set_track(self, track_id: str, duration: int):
        """设置当前播放的歌曲 duration单位：ms"""
        if self.track_id and self.track_offset:
            self.lyric_file_manage.set_offset_file(self.track_id, self.track_offset)
            self.lyric_file_manage.set_offset_file("api_offset", self.global_offset)

        self.track_id = track_id
        self.duration = duration
        if track_id:
            self.lrc_file = self.lyric_file_manage.read_lyric_file(track_id)
        else:
            self.lrc_file = LrcFile()

        self.trans_mode = (self.preferred_trans_mode if self.preferred_trans_mode in self.lrc_file.available_trans()
                           else TransType.NON)

    def set_trans_mode(self, mode: TransType) -> bool:
        """记住翻译偏好，当前歌曲不支持时仅临时显示原文。"""
        self.preferred_trans_mode = mode
        available = not self.lrc_file.empty(mode)
        self.trans_mode = mode if available else TransType.NON
        self._show_last_lyric()
        return available

    def _show_last_lyric(self) -> bool:
        """显示当前进度之前的非空白歌词，返回是否有可显示的歌词。"""
        lrc_file = self.lrc_file
        if lrc_file.empty() or lrc_file.is_instrumental():
            return False
        position = self.get_time()
        order = lrc_file.get_order_position(position)
        while order >= 0:
            timestamp = lrc_file.get_time(order)
            if timestamp <= position and lrc_file.trans_non_dict[timestamp].strip():
                self.show_content(order, 0)
                return True
            order -= 1
        return False

    def seek_to_position(self, position: int, is_show_last_lyric=True):
        """调整歌词播放进度 position单位：ms"""
        self.timer_start_value = int(time.time() * 1000) - position
        if is_show_last_lyric:
            self._show_last_lyric()
            self.thread_play_lrc.reset_position()

    def modify_offset(self, modify_value: int):
        """修改单个歌词文件的偏移"""
        self.track_offset += modify_value

    def modify_global_offset(self, modify_value: int):
        """修改全局偏移"""
        self.global_offset += modify_value

    def show_content(self, lyric_order, roll_time: int):
        """输出歌词"""
        lrc_file = self.lrc_file
        if lrc_file.is_instrumental():
            return
        time_stamp = lrc_file.get_time(lyric_order)

        if time_stamp == -1 or not lrc_file.trans_non_dict[time_stamp].strip():
            return

        if self.output_func:  # self.lyrics_window.text_show_signal.emit
            self.output_func(1, lrc_file.trans_non_dict[time_stamp], roll_time)
            if lrc_file.empty(self.trans_mode) or self.trans_mode == TransType.NON:
                self.output_func(2, "", 0)
            elif self.trans_mode == TransType.CHINESE:
                self.output_func(2, lrc_file.trans_chinese_dict[time_stamp], roll_time)
            elif self.trans_mode == TransType.ROMAJI:
                self.output_func(2, lrc_file.trans_romaji_dict[time_stamp], roll_time)

    def play_done_event_connect(self, func):
        """播放完毕的信号连接"""
        self.play_done_event_func = func


class LyricThread(threading.Thread):
    def __init__(self, player: LrcPlayer):
        super(LyricThread, self).__init__(target=self._play_lyric_thread, daemon=True)
        self.sleep = threading.Event()

        self.player_ = weakref.ref(player)
        self.is_running = True

    def reset_position(self):
        self.sleep.set()

    def _play_lyric_thread(self):
        while self.is_running:
            if self.sleep.is_set() and self.is_running:
                self.sleep.clear()
            if self.player.is_pause and self.is_running:
                self.sleep.wait()
                continue
            position = self.player.get_time()
            lyric_order = self.player.lrc_file.get_order_position(position)
            next_stamp = self.player.lrc_file.get_time(lyric_order + 1)
            if position > self.player.duration - 1200:  # 播放完毕
                if self.player.play_done_event_func and not self.player.is_pause:
                    self.player.play_done_event_func()  # 发送播放完毕信号
                self.sleep.wait()
                continue
            first_stamp = self.player.lrc_file.get_time(0)
            if position < first_stamp:  # 首行没有空白占位时，也要等待它的时间戳。
                self.sleep.wait((first_stamp - position) / 1000)
                continue
            if next_stamp == -2:
                self.player._show_last_lyric()
                self.sleep.wait(max(0.5, (self.player.duration - 1200 - position) / 1000))
                continue

            if lyric_order < 0:  # 无歌词
                self.sleep.wait(0.5)  # 开始检测何时播放完毕
                continue
            elif next_stamp < 0:
                next_stamp = self.player.duration

            show_time = next_stamp - position

            if show_time < 0:  # 位置判断变化导致时间错误 重新获取
                continue
            self.player.show_content(lyric_order, show_time)

            if next_stamp != self.player.duration:  # 播放最后一句时不需要等待
                self.sleep.wait(show_time / 1000)

    def terminate(self):
        self.is_running = False
        self.sleep.set()

    @property
    def player(self):
        player = self.player_()
        if not player:
            self.terminate()
            raise SystemExit(0)
        return player


if __name__ == '__main__':

    auth = SpotifyUserApi()
    user_current_playing = auth.get_current_playing()
    lrc = LrcPlayer(print)
    lrc.set_track(user_current_playing.track_id, user_current_playing.duration)
    lrc.seek_to_position(user_current_playing.progress_ms)

    while True:
        time.sleep(1)
        print(lrc.get_time())
