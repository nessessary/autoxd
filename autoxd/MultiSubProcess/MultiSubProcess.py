#-*- coding:utf-8 -*-
"""多进程任务执行器。

任务和结果通过临时目录里的 pickle 文件传给子进程，不依赖 Redis。
对外保留原有 API:
    MultiSubProcess().Map(cpus, fname, fn, args).Run().Reduce()
    run_fn(fn, args, mod, cpu_num=0)

输入参数可以是 list / tuple / pd.DataFrame / pd.Series / np.ndarray。
结果通过 _reduce_results 合并，保持函数原本返回的数据类型:
  DataFrame -> concat, Series -> concat, list -> extend,
  tuple -> 拼接回 tuple, ndarray -> concatenate, dict -> merge, set -> union。
"""
import math
import os
import pickle
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd


def _split_data(data, cpus):
    """把一个输入数据拆成 cpus 个连续块。"""
    if cpus <= 0:
        raise ValueError('cpus must be > 0')
    if isinstance(data, (pd.DataFrame, pd.Series)):
        n = len(data)
        if n == 0:
            return [data]
        cpus = min(cpus, n)
        base, rem = divmod(n, cpus)
        out = []
        start = 0
        for i in range(cpus):
            size = base + (1 if i < rem else 0)
            out.append(data.iloc[start:start + size])
            start += size
        return out
    if isinstance(data, np.ndarray):
        if data.ndim == 0:
            return [data]
        n = len(data)
        if n == 0:
            return [data]
        cpus = min(cpus, n)
        base, rem = divmod(n, cpus)
        out = []
        start = 0
        for i in range(cpus):
            size = base + (1 if i < rem else 0)
            out.append(data[start:start + size])
            start += size
        return out
    if isinstance(data, (list, tuple)):
        n = len(data)
        if n == 0:
            return []
        # 参数较少时也每个任务至少收到一块（保持原输入类型）
        cpus = min(cpus, n)
        base, rem = divmod(n, cpus)
        out = []
        start = 0
        for i in range(cpus):
            size = base + (1 if i < rem else 0)
            out.append(data[start:start + size])
            start += size
        return out
    raise TypeError(
        'params must be list/tuple/DataFrame/Series/ndarray, got %s'
        % type(data).__name__)


def _split_params(params, cpus):
    """拆分 Map 参数。

    - list / tuple / DataFrame / Series / ndarray: 直接按块拆
    - tuple(data, extra...): 拆第一项 data，extra 复制到每个子任务
    """
    if cpus <= 0:
        raise ValueError('cpus must be > 0')
    if isinstance(params, tuple):
        if len(params) == 0:
            return []
        data = params[0]
        other = params[1:]
        chunks = _split_data(data, cpus)
        if other:
            return [tuple([chunk] + list(other)) for chunk in chunks]
        return chunks
    return _split_data(params, cpus)


def _reduce_results(results):
    """按结果类型合并多个子任务结果，尽量保持原类型。"""
    results = [r for r in results if r is not None]
    if not results:
        return None
    if len(results) == 1:
        return results[0]
    first = results[0]
    if isinstance(first, pd.DataFrame):
        if all(isinstance(r, pd.DataFrame) for r in results):
            return pd.concat(results, ignore_index=False, sort=False)
    elif isinstance(first, pd.Series):
        if all(isinstance(r, pd.Series) for r in results):
            return pd.concat(results, ignore_index=False, sort=False)
    elif isinstance(first, list):
        if all(isinstance(r, list) for r in results):
            out = []
            for r in results:
                out.extend(r)
            return out
    elif isinstance(first, tuple):
        if all(isinstance(r, tuple) for r in results):
            out = []
            for r in results:
                out.extend(r)
            return tuple(out)
    elif isinstance(first, np.ndarray):
        if all(isinstance(r, np.ndarray) for r in results):
            return np.concatenate(results, axis=0)
    elif isinstance(first, dict):
        if all(isinstance(r, dict) for r in results):
            out = {}
            for r in results:
                out.update(r)
            return out
    elif isinstance(first, set):
        if all(isinstance(r, set) for r in results):
            out = set()
            for r in results:
                out.update(r)
            return out
    elif isinstance(first, str):
        if all(isinstance(r, str) for r in results):
            return ''.join(results)
    elif isinstance(first, bytes):
        if all(isinstance(r, bytes) for r in results):
            return b''.join(results)
    raise TypeError(
        'MultiSubProcess cannot merge results of type %s'
        % type(first).__name__)


class MultiSubProcess(object):
    """多任务并行执行器。

    每个任务启动一个独立子进程执行，避免模块名冲突和全局状态污染；
    任务与结果通过临时目录中的 pickle 文件交换。
    """

    def __init__(self):
        self.tasks = []
        self.task_id = 0
        self.temp_dir = None
        self._task_files = []
        self._result_files = []
        self._error_files = []
        self._Clear()

    def Map(self, cpus, fname, fn, *args):
        """把一个任务函数及其参数拆成多个子任务。

        fname: 调用者文件路径，包含 fn 函数
        fn: 执行函数
        args: 参数；支持 list/tuple/DataFrame/Series/ndarray，
              或 (data, extra...) 形式把额外参数传给每个子任务
        """
        if not callable(fn):
            raise TypeError('fn must be callable')
        if not args:
            raise TypeError('Map requires params')
        if not cpus or cpus <= 0:
            cpus = max(1, (os.cpu_count() or 2) - 1)
        fname = os.path.abspath(fname)
        if not os.path.isfile(fname):
            raise FileNotFoundError(fname)
        params = args[0] if len(args) == 1 else args
        splitted_args = _split_params(params, cpus)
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
        self._clear_temp()
        self.temp_dir = tempfile.mkdtemp(prefix='autoxd_multi_')
        exec_script = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            'MultiSubProcess_exec.py')

        env = os.environ.copy()
        env.setdefault('AUTOXD_ROOT_DIR', os.path.dirname(os.path.abspath(sys.argv[0])))

        processes = []
        try:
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
        except Exception:
            for _, proc in processes:
                try:
                    proc.kill()
                    proc.wait()
                except Exception:
                    pass
            self._clear_temp()
            raise

        failed = []
        for i, proc in processes:
            rc = proc.wait()
            if rc != 0:
                failed.append((i, rc))
        if failed:
            print('MultiSubProcess: child failed:', failed, file=sys.stderr)

    def Reduce(self):
        """读取子进程结果并合并。

        单次 Map 时返回合并后的结果本身（与 fn 返回类型一致）；
        多次 Map 时返回与 Map 调用顺序对应的结果列表。
        """
        if not self.tasks:
            return []
        if not self._result_files:
            raise RuntimeError('MultiSubProcess.Run() must be called before Reduce()')
        max_id = max(t['task_id'] for t in self.tasks)
        result = []
        for task_id in range(max_id + 1):
            values = []
            for i, task in enumerate(self.tasks):
                if task['task_id'] != task_id:
                    continue
                error_file = self._error_files[i]
                if os.path.isfile(error_file):
                    with open(error_file, 'rb') as f:
                        err = pickle.load(f)
                    raise RuntimeError(
                        'MultiSubProcess task %d (%s.%s) failed:\n%s' % (
                            i, os.path.basename(task['fname']), task['fn_name'],
                            err.get('traceback', err)))
                result_file = self._result_files[i]
                if not os.path.isfile(result_file):
                    raise RuntimeError(
                        'MultiSubProcess task %d result missing: %s' %
                        (i, result_file))
                with open(result_file, 'rb') as f:
                    r = pickle.load(f)
                values.append(r)
            result.append(_reduce_results(values))
        if max_id == 0:
            return result[0]
        return result

    def _clear_temp(self):
        if self.temp_dir and os.path.isdir(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir = None
        self._task_files = []
        self._result_files = []
        self._error_files = []

    def _Clear(self):
        """清空任务记录和临时文件。"""
        self._clear_temp()
        self.tasks = []
        self.task_id = 0

    clear = _Clear

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._Clear()

    def __del__(self):
        try:
            self._clear_temp()
        except Exception:
            pass


def run_fn(fn, args, mod, cpu_num=0):
    """快捷执行一个多进程任务并返回结果。

    cpu_num == 1 时直接在当前进程执行，不走子进程。
    cpu_num == 0 时使用 CPU 核数减 1 个任务。
    返回值与直接调用 fn(args) 的类型和结构一致。
    """
    if cpu_num == 1:
        return fn(args)
    if not cpu_num or cpu_num <= 0:
        cpu_num = max(1, (os.cpu_count() or 2) - 1)
    multi = MultiSubProcess()
    try:
        multi.Map(cpu_num, mod, fn, args)
        multi.Run()
        return multi.Reduce()
    finally:
        multi._Clear()
