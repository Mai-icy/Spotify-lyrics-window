#!/usr/bin/python
# -*- coding:utf-8 -*-
from pathlib import Path
import sys
import tempfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "SpotifyLyricWindow"

if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))


def pytest_sessionstart(session):
    """收集测试前隔离运行数据，销毁延迟到进程退出的对象也不能写入真实配置或歌词。"""
    from common import config

    root = Path(tempfile.mkdtemp(prefix='spotify-lyrics-tests-'))
    config.SETTING_TOML_PATH = root / 'setting.toml'
    config.Config.CommonConfig.PathConfig.lyrics_file_path = str(root / 'lyrics')
    config.Config.CommonConfig.PathConfig.temp_file_path = str(root / 'cache')
    config.Config.CommonConfig.ClientConfig.client_id = ''
    config.Config.CommonConfig.ClientConfig.client_secret = ''

    from common import path

    path.ORI_LRC_PATH = path.LRC_PATH
    path.ORI_TEMP_PATH = path.TEMP_PATH
    path.SETTING_TOML_PATH = config.SETTING_TOML_PATH
    path.TOKEN_PATH = root / 'token'
    path.TOKEN_PATH.write_text('{}', encoding='utf-8')
    path.ERROR_LOG_PATH = root / 'error.log'
