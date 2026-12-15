#-*- coding:utf-8 -*-
#把主目录放到路径中， 这样可以支持不同目录中的模块 import
import importlib.util
import os
import pickle
import sys
import traceback

"""作为并行的中间跳板"""


def getMainDir():
    add_path = os.path.dirname(__file__)
    add_path = os.path.abspath(add_path)
    return add_path


def getImportName(fname):
    bname = os.path.basename(fname)
    module = bname.split('.')[0]
    return module


def AddPath(fname):
    """把模块所在目录加入 sys.path"""
    mysourcepath = os.path.dirname(os.path.abspath(fname))
    if mysourcepath not in sys.path:
        sys.path.insert(0, mysourcepath)


def load_module(fname):
    AddPath(fname)
    module_name = getImportName(fname)
    spec = importlib.util.spec_from_file_location(module_name, fname)
    if spec is None or spec.loader is None:
        raise ImportError('cannot load module: %s' % fname)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def main(args):
    if len(args) < 2:
        print('usage: MultiSubProcess_exec.py task.pkl result.pkl [error.pkl]')
        sys.exit(2)
    task_file = args[0]
    result_file = args[1]
    error_file = args[2] if len(args) > 2 else result_file + '.err'

    try:
        with open(task_file, 'rb') as f:
            task = pickle.load(f)
        fname = task['fname']
        fn_name = task['fn_name']
        arg = task['arg']

        module = load_module(fname)
        fn = getattr(module, fn_name)
        r = fn(arg)

        with open(result_file, 'wb') as f:
            pickle.dump(r, f, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        tb = traceback.format_exc()
        print(tb)
        try:
            with open(error_file, 'wb') as f:
                pickle.dump({'traceback': tb}, f, protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
