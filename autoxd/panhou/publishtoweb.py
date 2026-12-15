#-*- coding:utf-8 -*-
#把主目录放到路径中， 这样可以支持不同目录中的库
import os
import numpy as np
import pandas as pd
import sys,shutil
from autoxd import agl
from autoxd.pypublish.publish import *
#from pypublish import publish
"""实现发布后的数据导入web的发布中, 为了不与老的冲突， 因此派生一个新的类"""

class PublishToWeb(Publish):
    """支持把本地的发布数据拷贝到web的发布目录
    日期->title->content"""
    def _clearPath(self):
        """清空发布目录, 因为发布目录现在是写死的，因此不需要参数"""
        cur_path = os.path.dirname(__file__)
        path = cur_path + '/html'
        shutil.rmtree(path)
    def publish(self):
        """拷贝到目标目录后清空发布目录"""
        Publish.publish(self)
        #提取title
        #文件与publish里的路径相同
        fname = self.redirect_fname
        f = open(fname, "r", encoding='utf-8')
        output = f.readlines()
        f.close()
        title = ''
        for n in output:
            count = 0
            for c in n:
                if ord(c)>128:
                    #发现中文
                    title = n.replace('\n','')
                    break
        assert(title != '')#标题必须包括中文 resort_fn需要打印一行中文
        dirPublish = 'E:/workc/MyWorkSource/wk/stocksign/static/publish/'
        dirPublish = 'c:/workc/MyWorkSource/wk/stocksign/static/publish/'
        dirPublish += agl.CurDay()+'/'+title
        try:
            shutil.copytree(os.getcwd()+'\\html\\', dirPublish)
            print('output tp dir => %s'%(dirPublish))
        except:
            print('覆盖不支持, 一天只跑一次')

        #清空发布目录, 因为在publish之前清空的话log.txt还处于打开状态
        self._clearPath()

class PublishToWebEx(PublishToWeb):
    def __init__(self, publish_name):
        dirPublish = 'c:/workc/MyWorkSource/wk/stocksign/static/publish/'
        self.dirPublish = dirPublish + '/' + publish_name
        publish.Publish.__init__(self, is_run_shell=False)
    def publish(self):
        publish.Publish.publish(self)
        #先拷贝到目标目录再清空中间目录
        html_dir = os.getcwd()+'\\html\\'
        if os.path.exists(self.dirPublish):
            agl.removeDir(self.dirPublish)
            os.rmdir(self.dirPublish)
        shutil.copytree(html_dir, self.dirPublish)
        agl.removeDir(html_dir)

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