#coding:utf8
"""同花顺 F10 页面下载器(Selenium)."""
import os
import shutil
import time

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
except Exception:
    webdriver = None
    Service = None


class DownThsHtml(object):
    """Selenium 版下载器."""

    def __init__(self, is_asyc=True, is_headless=True, is_incognito=True,
                 user_data='', port='9222', first_wait=2.0, poll_wait=1.0):
        if webdriver is None:
            raise RuntimeError('selenium 未安装, 无法使用浏览器下载模式')
        self.is_asyc = is_asyc
        self.first_wait = first_wait
        self.poll_wait = poll_wait
        chrome_options = Options()
        if is_headless:
            chrome_options.add_argument('--headless=new')
        if is_incognito:
            chrome_options.add_experimental_option('excludeSwitches', ['enable-logging'])
            chrome_options.add_experimental_option('excludeSwitches', ['enable-automation'])
            chrome_options.add_experimental_option('useAutomationExtension', False)
            chrome_options.add_argument('log-level=3')
            prefs = {'profile.managed_default_content_settings.images': 2}
            chrome_options.add_experimental_option('prefs', prefs)
            chrome_options.add_argument('--disable-gpu')
            chrome_options.add_argument('--remote-debugging-port=%s' % port)
            chrome_options.add_argument('--incognito')
            chrome_options.add_argument('--no-sandbox')
            chrome_options.add_argument('--disable-dev-shm-usage')
            chrome_options.add_argument('--disable-features=NetworkService')
            chrome_options.add_argument('blink-settings=imagesEnabled=false')
            chrome_options.add_argument('--dns-prefetch-disable')
            chrome_options.add_argument('--disable-extensions')
            if user_data.find('ths') >= 0:
                chrome_options.add_argument('--enable-unsafe-swiftshader')
        if user_data != '':
            chrome_options.add_argument('--user-data-dir=%s' % user_data)
        if is_asyc:
            chrome_options.set_capability('pageLoadStrategy', 'none')
        try:
            driver_path = os.environ.get('AUTOXD_CHROMEDRIVER', '').strip()
            if not driver_path:
                driver_path = shutil.which('chromedriver') or ''
            if driver_path and Service is not None:
                self.browser = webdriver.Chrome(
                    service=Service(executable_path=driver_path),
                    options=chrome_options,
                )
            else:
                self.browser = webdriver.Chrome(options=chrome_options)
        except Exception as e:
            print(e.args, str(e), repr(e))
            print('run webdriver_update.py at administrator')
            raise
        self.browser.implicitly_wait(30)
        self.browser.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
            'source': """
            Object.defineProperty(navigator, 'webdriver', {
              get: () => undefined
            })
          """
        })
        self.prev_html_size = 0
        self.blocked = False

    def get_html(self, url):
        """同步状态get比较慢, 大概比异步慢10倍"""
        if self.blocked:
            return ''
        if self.is_asyc:
            self.browser.get(url)
            self.prev_html_size = 0
        html = ''
        for i in range(10):
            try:
                if not self.is_asyc:
                    self.browser.get(url)
                else:
                    n = self.first_wait if i == 0 else self.poll_wait
                    time.sleep(n)
                    confirm_url = self.browser.execute_script(
                        'return document.location.href')
                    if confirm_url != url:
                        if confirm_url.find('chrome-error:') >= 0:
                            self.browser.get(url)
                html = self.browser.execute_script(
                    'return document.documentElement.outerHTML')
                if 'Nginx forbidden' in html:
                    self.blocked = True
                    print('[THS] 403 forbidden, IP 可能被封禁, 停止请求')
                    return ''
                if self.is_asyc:
                    cur_size = len(html)
                    if cur_size == self.prev_html_size and cur_size > 0:
                        self.prev_html_size = 0
                        if html.find('</html>') > 0:
                            self.browser.execute_script('window.stop();')
                            break
                    else:
                        self.prev_html_size = cur_size
                else:
                    break
            except Exception as e:
                print(e.args, str(e), repr(e))
                time.sleep(2)
        return html

    def downhtml(self, url, headers=None):
        return self.get_html(url)

    def close(self):
        try:
            self.browser.quit()
        except Exception:
            pass
        time.sleep(2)
