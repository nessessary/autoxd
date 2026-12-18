#-*- coding:utf-8 -*-
#把主目录放到路径中， 这样可以支持不同目录中的库
import os
import numpy as np
import pandas as pd
import sys,shutil
from autoxd import agl
from autoxd.pypublish.publish import *

PANHOU_DIR = os.path.dirname(os.path.abspath(__file__))
HTML_DIR = os.path.join(PANHOU_DIR, 'html')


class PublishToWeb(Publish):
    """发布到盘后目录下的 html/，可选自动弹出浏览器。"""

    def __init__(self, *args, **kwargs):
        # Publish 内部使用相对 cwd 的 html 路径，这里固定到盘后目录
        info = publishinfo()
        name = os.path.basename(info[0]).replace('.py', '')
        module = str(info[1]).replace('<', '').replace('>', '')
        name = ''.join(ch for ch in (name + '_' + module) if ch not in '\\/:*?"<>|')
        old_cwd = os.getcwd()
        os.makedirs(PANHOU_DIR, exist_ok=True)
        os.chdir(PANHOU_DIR)
        try:
            super(PublishToWeb, self).__init__(*args, **kwargs)
        finally:
            os.chdir(old_cwd)
        self.name = name
        self.path = HTML_DIR + os.sep
        self.redirect_fname = os.path.join(HTML_DIR, os.path.basename(self.redirect_fname))
        self._report_dir_ready = False

    def _clearPath(self):
        shutil.rmtree(HTML_DIR, ignore_errors=True)

    def use_log_title(self):
        """读取重定向日志中的中文标题，并把本次输出切换到 html/日期/标题/ 目录。"""
        if getattr(self, '_report_dir_ready', False):
            return
        title = ''
        try:
            self.logfile.flush()
            with open(self.redirect_fname, 'r', encoding='utf-8') as f:
                for line in f:
                    if any(ord(c) > 128 for c in line):
                        title = line.strip()
                        break
        except Exception:
            title = ''
        safe_title = ''.join(ch for ch in title if ch not in '\\/:*?"<>|').strip()
        if not safe_title:
            safe_title = self.name
        report_dir = os.path.join(HTML_DIR, agl.CurDay(), safe_title)
        os.makedirs(report_dir, exist_ok=True)
        old_redirect = self.redirect_fname
        try:
            self.logfile.flush()
            self.logfile.close()
        except Exception:
            pass
        new_log = os.path.join(report_dir, 'log' + str(os.getpid()) + '.txt')
        try:
            if os.path.isfile(old_redirect):
                if os.path.isfile(new_log):
                    os.remove(new_log)
                shutil.move(old_redirect, new_log)
        except Exception:
            pass
        self.logfile = open(new_log, 'a', encoding='utf-8')
        sys.stdout = self.logfile
        self.redirect_fname = new_log
        self.path = report_dir + os.sep
        self._report_dir_ready = True

    def publish(self):
        self.use_log_title()
        Publish.publish(self)
        fname = self.path + self.name + str(os.getpid()) + '.html'
        print('output html => %s' % fname)


class PublishToWebEx(PublishToWeb):
    def __init__(self, publish_name):
        self.publish_name = publish_name
        super(PublishToWebEx, self).__init__(is_run_shell=False)

    def publish(self):
        Publish.publish(self)


import unittest
class mytest(unittest.TestCase):
    def test_publishToWeb(self):
        p = PublishToWeb(is_run_shell=False)
        print('你好')
        p.publish()
    def _test_PublishToWebEx(self):
        P = PublishToWebEx('AAA')
        print('adfd')

if __name__ == "__main__":
    unittest.main()
