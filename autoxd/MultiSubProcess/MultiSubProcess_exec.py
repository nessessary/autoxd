#-*- coding:utf-8 -*-
"""MultiSubProcess 子进程入口。

用法:
    python MultiSubProcess_exec.py task.pkl result.pkl [error.pkl]
"""
import importlib.util
import os
import pickle
import sys
import traceback


def getImportName(fname):
    return os.path.basename(fname).split('.')[0]


def AddPath(fname):
    """把模块所在目录加入 sys.path，兼容 panhou 等平铺 import 模块。"""
    module_dir = os.path.dirname(os.path.abspath(fname))
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)


def _add_package_parent():
    """把仓库根目录加入 sys.path，保证子进程能 import autoxd。"""
    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
    if root not in sys.path:
        sys.path.insert(0, root)


def load_module(fname):
    AddPath(fname)
    _add_package_parent()
    module_name = getImportName(fname)
    spec = importlib.util.spec_from_file_location(module_name, fname)
    if spec is None or spec.loader is None:
        raise ImportError('cannot load module: %s' % fname)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def run_task(task):
    module = load_module(task['fname'])
    fn = getattr(module, task['fn_name'])
    return fn(task['arg'])


def main(args):
    if len(args) < 2:
        print('usage: MultiSubProcess_exec.py task.pkl result.pkl [error.pkl]',
              file=sys.stderr)
        return 2
    task_file = args[0]
    result_file = args[1]
    error_file = args[2] if len(args) > 2 else result_file + '.err'
    try:
        with open(task_file, 'rb') as f:
            task = pickle.load(f)
        result = run_task(task)
        with open(result_file, 'wb') as f:
            pickle.dump(result, f, protocol=pickle.HIGHEST_PROTOCOL)
        return 0
    except Exception:
        tb = traceback.format_exc()
        print(tb, file=sys.stderr)
        try:
            with open(error_file, 'wb') as f:
                pickle.dump({'traceback': tb}, f, protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:
            pass
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
