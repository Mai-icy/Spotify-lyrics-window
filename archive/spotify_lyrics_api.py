#!/usr/bin/python
# -*- coding:utf-8 -*-
"""已失效的 Spotify Web Player 歌词接口，仅保留作历史参考。

2026-12 归档，不由应用导入，也不作为歌词源。
旧实现依赖 sp_dc、固定 TOTP 参数和 pyotp==2.9.0；不再维护或保证可用。
参考：https://github.com/akashrchandran/spotify-lyrics-api/
"""
import json
import time

import pyotp
import requests

from common.api.exceptions import UserError, NetworkError
from common.api.lyric_api.spotify_api import SpotifyApi
from common.lyric.lyric_type import LrcFile
from common.path import BASE_PATH


LYRIC_TOKEN_PATH = BASE_PATH / "resource/lyric_token"


class SpotifyLyricsApi(SpotifyApi):
    _FETCH_LYRIC_URL = "https://spclient.wg.spotify.com/color-lyrics/v2/track/{}?format=json&market=from_token"

    _TOKEN_URL = 'https://open.spotify.com/get_access_token?reason=transport&productType=web_player'
    _SERVER_TIME_URL = 'https://open.spotify.com/server-time'
    _SECRET_BASE32 = 'GU2TANZRGQ2TQNJTGQ4DONBZHE2TSMRSGQ4DMMZQGMZDSMZUG4'
    # 参考 https://github.com/akashrchandran/spotify-lyrics-api/

    def __init__(self, sp_dc: str):
        super().__init__()
        self.sp_dc = sp_dc

    def fetch_song_lyric(self, song_id: str):
        self._check_token_expired()
        lyric_token = self._load_lyric_token()

        url = self._FETCH_LYRIC_URL.format(song_id)

        proxy = self._get_proxy()

        header = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:124.0) Gecko/20100101 Firefox/124.0",
            "referer": "https://open.spotify.com/",
            "origin": "https://open.spotify.com/",
            "accept": "application/json",
            "app-platform": "WebPlayer",
            "spotify-app-version": "1.2.61.20.g3b4cd5b2",
            "authorization": "Bearer {0}".format(lyric_token["accessToken"])
        }

        lrc_file = LrcFile()
        try:
            res = requests.get(url, headers=header, proxies=proxy)
        except requests.RequestException:
            raise NetworkError("spotify歌词api获取失败")
        if res.status_code == requests.status_codes.codes.not_found:
            return lrc_file
        if res.status_code == requests.status_codes.codes.unauthorized:
            self.is_login = False
            raise UserError("web 会话未登录")
        if res.status_code in (requests.status_codes.codes.forbidden, requests.status_codes.codes.bad):
            self.is_login = False
            raise UserError("web token已失效, 请重新获取")

        res_json = res.json()

        for line in res_json['lyrics']['lines']:
            lrc_file.trans_non_dict[int(line['startTimeMs'])] = line['words']

        return lrc_file

    def _check_token_expired(self):
        cache_data = self._load_lyric_token()
        if 'accessToken' not in cache_data or cache_data['expiration'] < int(time.time() * 1000):
            self._get_lyric_token()

    def _get_lyric_token(self):
        server_time = self._get_server_time()
        totp = self._generate_totp(server_time)
        proxy = self._get_proxy()
        params = {
            'reason': 'transport',
            'productType': 'web_player',
            'totp': totp,
            'totpServer': totp,
            'totpVer': '5',
            'sTime': str(server_time),
            'cTime': str(server_time) + '.233'
        }
        headers = {
            'Referer': 'https://open.spotify.com/',
            'Origin': 'https://open.spotify.com/',
            'Cookie': f'sp_dc={self.sp_dc}'
        }
        response = requests.get(self._TOKEN_URL, headers=headers, params=params, proxies=proxy)
        response.raise_for_status()
        data = response.json()
        if data.get('isAnonymous'):
            raise UserError("请在配置文件更新sp_dc")

        lyric_token = {'accessToken': data['accessToken'], 'expiration': data['accessTokenExpirationTimestampMs']}
        with LYRIC_TOKEN_PATH.open("w") as f:
            json.dump(lyric_token, f)
        return lyric_token

    def _get_server_time(self):
        proxy = self._get_proxy()
        headers = {
            'Referer': 'https://open.spotify.com/',
            'Origin': 'https://open.spotify.com/',
            'Cookie': f'sp_dc={self.sp_dc}'
        }
        response = requests.get(self._SERVER_TIME_URL, headers=headers, proxies=proxy)
        if response.status_code != 200:
            raise NetworkError("spotify服务器时间获取失败")
        return response.json()['serverTime']

    def _generate_totp(self, server_time):
        totp = pyotp.TOTP(self._SECRET_BASE32, interval=30, digest='sha1')
        return totp.at(int(server_time))

    @staticmethod
    def _load_lyric_token():
        if LYRIC_TOKEN_PATH.exists():
            with LYRIC_TOKEN_PATH.open('r') as f:
                return json.load(f)
        return {}
