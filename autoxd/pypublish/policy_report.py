#-*- coding:utf-8 -*-
import os
import textwrap
import numpy as np
import pandas as pd
import sys
from autoxd import agl

HTML_ROW_WIDTH = 65  # 保持原表格宽度：每行最多约65字符，超出自动换行


def _html_pre(content) -> str:
    return '<pre>%s</pre>' % content


def _wrap_text(text, width: int) -> list:
    text = str(text)
    out = []
    raw_lines = text.splitlines()
    if not raw_lines:
        return ['']
    for raw in raw_lines:
        if raw == '':
            out.append('')
            continue
        try:
            chunks = textwrap.wrap(
                raw,
                width=max(int(width), 8),
                expand_tabs=False,
                replace_whitespace=False,
                drop_whitespace=False,
                break_long_words=True,
                break_on_hyphens=False,
            )
        except Exception:
            chunks = [raw]
        if not chunks:
            chunks = ['']
        out.extend(chunks)
    return out


def _row_to_full_text(row) -> str:
    """完整输出一行内容，禁止 pandas 截断；超宽内容换行，保持表格原宽度。"""
    if isinstance(row, pd.Series):
        keys = [str(k) for k in row.index]
        vals = list(row.tolist())
        if not keys:
            return ''
        key_width = max(len(k) for k in keys)
        value_width = max(12, HTML_ROW_WIDTH - key_width - 2)
        lines = []
        for key, val in zip(keys, vals):
            chunks = _wrap_text(val, value_width)
            lines.append(key.ljust(key_width) + '  ' + chunks[0].rjust(value_width))
            prefix = ' ' * key_width + '  '
            for chunk in chunks[1:]:
                lines.append(prefix + chunk.rjust(value_width))
        return '\n'.join(lines)
    return '\n'.join(_wrap_text(row, HTML_ROW_WIDTH))


def df_to_html_table(df: pd.DataFrame, color='white'):
    """df转化为html表格输出, 有图片字段的话按图片输出 ; 自动获取img col
    df : 数据源
    color : background
    return: str html
    
    #sample##
    df = pd.DataFrame( [["1","2","img_path1", "img_path2"]] )
    df_to_html_table(df)
    """
    if df is None or len(df) == 0:
        return '<p>no data</p>'
    # 找到img字段 ， 不需要在一起
    df_img_col_indexs = []
    probe_rows = min(len(df), 100)
    for i, col in enumerate(df.columns):
        for v in df.iloc[:probe_rows, i]:
            s = str(v).strip()
            if s and s.lower() != 'nan' and os.path.isfile(s):
                df_img_col_indexs.append(i)
                break

    img_cols = list(df.columns[df_img_col_indexs])
    parts = [
        '<html xmlns="http://www.w3.org/1999/xhtml" lang="en">'
        '<head><title>report</title>\n</head>\n<body><table>'
    ]
    for i in range(len(df)):
        parts.append('<tr style="background-color:%s">' % color)
        row = df.iloc[i]
        row = row.drop(img_cols)
        if len(row.tolist()) == 1:
            row = row[0]
        s = _row_to_full_text(row)
        parts.append('<td>%s</td>' % _html_pre(s))
        for j in df_img_col_indexs:
            path = str(df.iloc[i][df.columns[j]])
            parts.append(
                '<td>Row %i, column <img src="%s"/></td>'
                % (i, os.path.basename(path))
            )
        parts.append('</tr>\n')
    parts.append('</table>\n</body>\n</html>\n')
    return ''.join(parts)
