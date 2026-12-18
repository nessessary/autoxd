# coding: utf-8
"""live_infer 应用入口。"""

from __future__ import annotations

import argparse
import sys


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="live_infer: 双周期行情标注与 Play 复盘工具")
    parser.add_argument("--code", default=None, help="股票代码，如 002436")
    parser.add_argument("--speed", type=float, default=None, help="Play 默认倍速")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # 让用户在没有安装包时可从仓库根目录用 python -m autoxd.live_infer 运行
    args = parse_args(argv)
    try:
        import pyqtgraph as pg
        from PyQt6.QtGui import QIcon
        from PyQt6.QtWidgets import QApplication
    except Exception as exc:
        print(f"缺少依赖: {exc}", file=sys.stderr)
        return 1
    from . import config
    from .core.controller import AppController
    from .ui.main_window import MainWindow
    from .ui.theme import APP_STYLE

    pg.setConfigOptions(antialias=True, background=config.COLORS.background, foreground=config.COLORS.text)

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("live_infer")
    if config.APP_ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(config.APP_ICON_PATH)))
    app.setStyleSheet(APP_STYLE)

    controller = AppController()
    if args.speed is not None and args.speed > 0:
        controller.set_speed(args.speed)
    code = args.code or config.DEFAULT_CODE
    window = MainWindow(controller=controller, default_code=code)
    window.show()
    window.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
