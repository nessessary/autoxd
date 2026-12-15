#-*- coding:utf-8 -*-
import os
import math
import shutil
import pickle
import subprocess
import sys
import tempfile

import pandas as pd

"""手工实现并行，用单个 subprocess 来跑，通过临时文件传递任务和结果"""


def getMainDir():
    add_path = os.path.dirname(__file__) + '/..'
    add_path = os.path.abspath(add_path)
    return add_path


def getResultName(i):
    return 'multi_' + str(i)


class MultiSubProcess(object):
    """任务执行表 task_id, module, fn, arg, result

    任务和结果通过临时目录里的 pickle 文件传给子进程。
    """

    def __init__(self):
        self.pd_task = pd.DataFrame()
        self.task_id = 0
        self.tasks = []
        self.temp_dir = None
        self._task_files = []
        self._result_files = []
        self._error_files = []
        self._Clear()

    def Map(self, cpus, fname, fn, *args, **kwargs):
        """map 参数，分解后记录任务

        fname: 调用者文件路径，包含 fn 函数
        fn: 执行函数
        args: map 的参数
        """
        fname = os.path.abspath(fname)
        # 分割参数
        splitted_args = pp_func_param(None, *args, cpu=cpus).params
        for arg in splitted_args:
            self.tasks.append({
                'task_id': self.task_id,
                'fname': fname,
                'fn_name': fn.__name__,
                'arg': arg,
            })
        self.task_id += 1

    def Run(self):
        if not self.tasks:
            return
        # 清理上一次运行留下的临时文件
        self._clear_temp()
        self.temp_dir = tempfile.mkdtemp(prefix='autoxd_multi_')
        exec_script = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            'MultiSubProcess_exec.py')

        self.pd_task = pd.DataFrame([
            {
                'task_id': t['task_id'],
                'module': t['fname'],
                'fn': t['fn_name'],
            }
            for t in self.tasks
        ])
        print(self.pd_task)

        processes = []
        env = os.environ.copy()
        if 'AUTOXD_ROOT_DIR' not in env:
            env['AUTOXD_ROOT_DIR'] = os.path.dirname(os.path.abspath(sys.argv[0]))
        for i, task in enumerate(self.tasks):
            task_file = os.path.join(self.temp_dir, 'task_%d.pkl' % i)
            result_file = os.path.join(self.temp_dir, 'result_%d.pkl' % i)
            error_file = os.path.join(self.temp_dir, 'error_%d.pkl' % i)
            with open(task_file, 'wb') as f:
                pickle.dump(task, f, protocol=pickle.HIGHEST_PROTOCOL)
            self._task_files.append(task_file)
            self._result_files.append(result_file)
            self._error_files.append(error_file)
            cmd = [sys.executable, exec_script,
                   task_file, result_file, error_file]
            processes.append((i, subprocess.Popen(cmd, env=env)))

        failed = []
        for i, p in processes:
            rc = p.wait()
            if rc != 0:
                failed.append((i, rc))
        if failed:
            print('MultiSubProcess: child failed:', failed)

    def Reduce(self):
        """合并结果，返回各任务的 df
        return: list，有几个 Map list 里就有几个元素
        """
        if not self.tasks:
            return []
        if not self._result_files:
            raise RuntimeError('MultiSubProcess.Run() must be called before Reduce()')
        max_id = max(t['task_id'] for t in self.tasks)
        result = []
        for task_id in range(max_id + 1):
            frames = []
            for i, task in enumerate(self.tasks):
                if task['task_id'] != task_id:
                    continue
                error_file = self._error_files[i]
                if os.path.isfile(error_file):
                    with open(error_file, 'rb') as f:
                        err = pickle.load(f)
                    raise RuntimeError(
                        'MultiSubProcess task %d failed:\n%s' %
                        (i, err.get('traceback', err)))
                result_file = self._result_files[i]
                if not os.path.isfile(result_file):
                    raise RuntimeError(
                        'MultiSubProcess task %d result missing: %s' %
                        (i, result_file))
                with open(result_file, 'rb') as f:
                    r = pickle.load(f)
                if r is None:
                    continue
                frames.append(r)
            if not frames:
                df_result = pd.DataFrame([])
            elif len(frames) == 1:
                r0 = frames[0]
                df_result = r0 if isinstance(r0, pd.DataFrame) else pd.DataFrame(r0)
            else:
                df_result = pd.concat(frames, ignore_index=False, sort=False)
            result.append(df_result)
        return result

    def _clear_temp(self):
        if self.temp_dir and os.path.isdir(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir = None
        self._task_files = []
        self._result_files = []
        self._error_files = []

    def _Clear(self):
        """清空任务记录和临时文件"""
        self._clear_temp()
        self.tasks = []
        self.task_id = 0
        self.pd_task = pd.DataFrame()

    def __del__(self):
        try:
            self._clear_temp()
        except Exception:
            pass


class pp_func_param:
    """自动根据 cpu 个数裁剪参数长度 func, param, sub_func, func_import_modul, cpu"""

    def __init__(self, func, param, sub_func=None, func_import_modul=None, cpu=7):
        self.func = func
        self.cpu = cpu
        self.params = self._split(param)
        if isinstance(sub_func, type(None)):
            sub_func = tuple()
        self.sub_funcs = sub_func

    def _split(self, params):
        """分割参数
        param: 如果是 list，那么直接拆解；如果是 tuple，就拆解第一个，后面的合并上去
        """
        other = None
        if isinstance(params, tuple):
            other = params[1:]
            params = params[0]
        assert (type(params) == list or type(params) == tuple)
        if len(params) < self.cpu:
            self.cpu = len(params)
            if other is not None:
                return [tuple([[p]] + list(other)) for p in params]
            return params
        r = []
        splitted_size = math.ceil(float(len(params)) / self.cpu)
        for i in range(self.cpu):
            left = int(splitted_size * i)
            right = int(splitted_size * (i + 1))
            if i == self.cpu - 1:
                right = len(params)
            param = params[left:right]
            if len(param) > 0:
                if other is not None:
                    param = tuple([param] + list(other))
                r.append(param)
            else:
                self.cpu -= 1
        return r


def test(a):
    print('pid=', os.getpid(), a)
    return pd.DataFrame(a)


def test2(b):
    print('test2', b)
    return pd.DataFrame(b)


def test3(multi_arg):
    indexs, a, b = multi_arg
    return pd.DataFrame([[1, 2], [2, 4]])


def run_test3():
    df = run_fn(test3, (list(range(6)), 5, 6), __file__, 2)
    print(df)


def main(args):
    strs = ['adb', 'adf', 'dsfasd', 'adsf', 'dsf', 'sdf']
    multi = MultiSubProcess()
    multi.Map(3, __file__, test, strs)
    multi.Map(1, __file__, test2, list(range(20)))
    multi.Run()
    df1, df2 = multi.Reduce()
    print(df1)
    print(df2)


# 快捷执行
def run_fn(fn, args, mod, cpu_num=0):
    """多进程执行，并行；在 __main__ 里执行，不能在全局状态下执行
    fn: 执行函数
    args: fn 使用的参数
    mod: 模块名称，必须是 __file__
    cpu_num: 分割参数的任务数
    return: list fn 执行的结果
    """
    if cpu_num == 1:
        return fn(args)
    if cpu_num == 0:
        cpu_num = max(1, (os.cpu_count() or 2) - 1)
    multi = MultiSubProcess()
    multi.Map(cpu_num, mod, fn, args)
    multi.Run()
    return multi.Reduce()


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        run_test3()
    except Exception:
        main(None)
