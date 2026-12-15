#!/usr/bin/python
# -*- coding:utf-8 -*-
import math
import re
import threading
import time
from typing import List

import requests

from common.api.exceptions import NoneResultError, NetworkError
from common.api.lyric_api.base_lyric_api import BaseMusicApi
from common.lyric.lyric_type import LrcFile, TransType
from common.song_metadata.metadata_type import SongInfo, SongSearchInfo


class LrclibApi(BaseMusicApi):
    # API 文档：https://lrclib.net/docs
    _SEARCH_SONG_ID_URL = 'https://lrclib.net/api/search'
    _SEARCH_SONG_INFO_URL = 'https://lrclib.net/api/get/{}'
    _FETCH_LYRIC_URL = _SEARCH_SONG_INFO_URL

    header = {'User-Agent': 'SpotifyLyricsWindow/2.0 (https://github.com/Mai-icy/Spotify-lyrics-window)'}
    _request_lock = threading.Lock()
    _last_request_time = 0
    _request_interval = 1.5
    _blocked_until = 0

    def __init__(self):
        # 仅保留最近一次搜索结果（接口最多返回20条），不写入歌词库。
        self._search_cache = {}

    def _request_json(self, url: str, params: dict = None):
        with self._request_lock:
            if time.monotonic() < LrclibApi._blocked_until:
                raise NetworkError("LRCLIB 服务繁忙，请稍后重试")
            wait_time = self._request_interval - (time.monotonic() - LrclibApi._last_request_time)
            if wait_time > 0:
                time.sleep(wait_time)
            try:
                res = requests.get(url, params=params, headers=self.header, timeout=4)
            except requests.RequestException as e:
                raise NetworkError("LRCLIB 查询失败") from e
            finally:
                LrclibApi._last_request_time = time.monotonic()

            if res.status_code == 404:
                raise NoneResultError("该搜索词无对应歌曲")
            if res.status_code in (429, 503):
                try:
                    retry_after = float(res.headers.get('Retry-After', '60'))
                    if not math.isfinite(retry_after):
                        retry_after = 60
                except ValueError:
                    retry_after = 60
                # 冷却期间直接返回错误，避免后台线程长时间等待或继续请求。
                LrclibApi._blocked_until = time.monotonic() + max(self._request_interval, retry_after)
                raise NetworkError("LRCLIB 服务繁忙，请稍后重试")
            try:
                res.raise_for_status()
                return res.json()
            except (requests.RequestException, ValueError) as e:
                raise NetworkError("LRCLIB 查询失败") from e

    @staticmethod
    def _song_info(data: dict) -> SongInfo:
        try:
            duration = float(data['duration'])
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError
            duration = int(duration)
            if not isinstance(data['trackName'], str) or not isinstance(data['artistName'], str):
                raise ValueError
            return SongInfo(singer=data['artistName'], songName=data['trackName'], album=data.get('albumName'),
                            year=None, trackNumber=None, duration=f'{duration // 60}:{duration % 60:02d}',
                            genre=None, picBuffer=None)
        except (KeyError, TypeError, ValueError) as e:
            raise NetworkError("LRCLIB 返回数据异常") from e

    @staticmethod
    def _parse_lyric(data: dict) -> LrcFile:
        content = data.get('syncedLyrics')
        if data.get('instrumental') or not isinstance(content, str) or not content.strip():
            raise NoneResultError("该歌曲无同步歌词")
        lines, timestamps = [], []
        for line in content.splitlines():
            match = re.match(r'^\[(\d{1,2}):([0-5]\d)(?:[.:](\d+))?\](.*)$', line)
            if not match:
                continue
            minute, second, fraction, text = match.groups()
            fraction = (fraction or '0')[:3].ljust(3, '0')
            timestamp = int(minute) * 60000 + int(second) * 1000 + int(fraction)
            if text.strip():
                timestamps.append(timestamp)
            # 统一秒级、一位分钟等写法，复用现有解析器。
            lines.append(f'[{int(minute):02d}:{second}.{fraction}]{text}')
        if (not timestamps or timestamps != sorted(timestamps) or
                (len(timestamps) > 1 and len(set(timestamps)) < 2)):
            raise NoneResultError("该歌曲无同步歌词")
        try:
            duration = float(data['duration'])
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError
        except (KeyError, TypeError, ValueError) as e:
            raise NetworkError("LRCLIB 返回数据异常") from e
        if timestamps[-1] > duration * 1000 + 2000:
            raise NoneResultError("该歌曲无同步歌词")
        lrc_file = LrcFile()
        lrc_file.load_content('\n'.join(lines), TransType.NON)
        lrc_file.trans_non_dict = dict(sorted(lrc_file.trans_non_dict.items()))
        return lrc_file

    def search_song_id(self, keyword: str, page: int = 1) -> List[SongSearchInfo]:
        # v1搜索不支持分页；只展示能用于同步播放的候选。
        if page != 1 or not keyword.strip():
            raise NoneResultError("该搜索词无对应歌曲")
        res_json = self._request_json(self._SEARCH_SONG_ID_URL, {'q': keyword.strip()})
        if not isinstance(res_json, list):
            raise NetworkError("LRCLIB 返回数据异常")
        song_info_list, cache = [], {}
        for data in res_json[:20]:
            if not isinstance(data, dict) or not isinstance(data.get('id'), int):
                raise NetworkError("LRCLIB 返回数据异常")
            try:
                self._parse_lyric(data)
            except NoneResultError:
                continue
            info = self._song_info(data)
            song_id = str(data['id'])
            song_info_list.append(SongSearchInfo(songName=info.songName, singer=info.singer,
                                                 duration=info.duration, idOrMd5=song_id))
            cache[song_id] = data
        self._search_cache = cache
        if not song_info_list:
            raise NoneResultError("该搜索词无对应歌曲")
        return song_info_list

    def _get_song_data(self, song_id: str) -> dict:
        song_id = str(song_id)
        if song_id in self._search_cache:
            return self._search_cache[song_id]
        data = self._request_json(self._SEARCH_SONG_INFO_URL.format(song_id))
        if not isinstance(data, dict) or str(data.get('id')) != song_id:
            raise NetworkError("LRCLIB 返回数据异常")
        return data

    def search_song_info(self, song_id: str, *, download_pic: bool = False, pic_size: int = 0) -> SongInfo:
        # LRCLIB 不提供封面，保留参数以兼容其他歌词源的调用方式。
        return self._song_info(self._get_song_data(song_id))

    def fetch_song_lyric(self, song_id: str) -> LrcFile:
        return self._parse_lyric(self._get_song_data(song_id))


if __name__ == '__main__':
    from pprint import pprint

    test_api = LrclibApi()
    print("\n----test----(search_song_id)")
    songs = test_api.search_song_id("swandivemori")
    pprint(songs)
    print("\n----test----(search_song_info)")
    pprint(test_api.search_song_info(songs[0].idOrMd5))
    print("\n----test----(fetch_song_lyric)")
    pprint(test_api.fetch_song_lyric(songs[0].idOrMd5).trans_non_dict)
