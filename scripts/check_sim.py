#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
仿真实训室 HTML 自检脚本

用法：
    python check_sim.py 路径/xxx.html
    python check_sim.py 路径/xxx.html --strict   # 警告也当作失败

只做静态扫描，检查「交付形态」和「关键要素」是否齐全。
通过不代表判分逻辑正确，下面六种情形仍需手工跑一遍：
    登录与换人 / 全对拿满分 / 全错 0 分 / 只做半关导出有分 / 关页面重开能恢复 / 全部完成后暂存已清空
"""

import os
import re
import sys

# ============================================================
# 外部资源引用：命中任意一条即判失败
# 单文件离线是硬要求，机房断网时任何外链都会让页面白屏
# ============================================================
EXTERNAL_PATTERNS = [
    (r'<script[^>]+src\s*=\s*["\']?\s*https?://', '外部脚本'),
    (r'<script[^>]+src\s*=\s*["\']?\s*//', '协议相对脚本'),
    (r'<link[^>]+href\s*=\s*["\']?\s*https?://', '外部样式表'),
    (r'<link[^>]+href\s*=\s*["\']?\s*//', '协议相对样式表'),
    (r'<img[^>]+src\s*=\s*["\']?\s*https?://', '外部图片'),
    (r'@import\s+(?:url\()?\s*["\']?https?://', 'CSS @import 外链'),
    (r'url\(\s*["\']?\s*https?://', 'CSS url() 外链'),
    (r'<iframe[^>]+src\s*=\s*["\']?\s*https?://', '外部 iframe'),
]

# ============================================================
# 必备要素：(键, 说明, 匹配模式列表, 是否硬性)
# 模式之间是「或」的关系，命中任意一个即算具备
# ============================================================
REQUIRED = [
    ('署名', '底部署名「阮丽梅©2026」',
     [r'阮丽梅\s*©\s*20\d{2}', r'阮丽梅\s*&copy;\s*20\d{2}'], True),

    ('返回', '顶部「返回实训中心」入口',
     [r'返回实训中心', r'返回中心', r'返回大厅'], True),

    ('成绩单', '成绩单导出入口',
     [r'成绩单', r'导出\s*PDF', r'打印成绩'], True),

    ('身份', '登录页登记姓名 / 学号',
     [r'姓名', r'学号'], True),

    ('登录页', '独立登录页，先登录再答题',
     [r'id\s*=\s*["\']?login', r'showLogin', r'screen-login', r'登录页'], True),

    ('重新登录', '清除记录后重新登录（换学生用）',
     [r'重新登录', r'换人登录', r'清除记录'], False),

    ('候选', '操作练习给候选让学生自己判断',
     [r'候选命令', r'pick-cmd', r'picksOf', r'候选'], False),

    ('解析锁定', '解析提交后才可见',
     [r'showSol', r'solWrap', r'提交之后才'], False),

    ('演示', '知识演示界面',
     [r'演示', r'演练', r'我已了解'], True),

    ('跳过', '跳过演示按钮',
     [r'跳过演示', r'跳过.*直接闯关', r'跳过'], True),

    ('操作练习', '操作练习窗口（命令 / 代码 / SQL / 交互）',
     [r'cmd', r'命令行', r'C:\\Users', r'不是内部或外部命令',
      r'<textarea[^>]+id\s*=\s*["\']?\w*(code|sql)',
      r'\bSELECT\b', r'运行结果', r'语法'], True),

    ('暂存', '答题进度自动暂存（localStorage）',
     [r'localStorage', r'sessionStorage'], True),

    ('完成度', '部分完成 / 完成度标注',
     [r'完成度', r'已完成', r'未完成', r'已作答'], True),

    ('分步', '计算题分步作答',
     [r'第\s*\d+\s*步', r'下一步', r'显示解析', r'解锁'], True),

    ('随机', '选项顺序随机化',
     [r'shuffle', r'Math\.random'], True),

    ('位置均衡', '答案位置均衡（不是每题单独 shuffle）',
     [r'buildOptionPools', r'resetOptionPools', r'targetPos', r'位置池', r'位置分配'], False),

    ('答案保护', '答案不明文存储（散列或编码）',
     [r'function H\s*\(', r'\batob\s*\(', r'答案不明文', r'加盐散列'], True),

    ('音效', 'WebAudio 合成音效',
     [r'AudioContext', r'webkitAudioContext'], False),

    ('满分', '每关 100 分标注',
     [r'100\s*分', r'/\s*100', r'满分'], True),

    ('练习', '练习模式（不计分重玩）',
     [r'练习模式', r'不计分'], False),
]


def read_html(path):
    """按 UTF-8 读取，遇到编码问题时替换非法字节，保证不中断扫描。"""
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


def scan_external(html):
    """返回命中的外部资源列表，元素为 (类别, 命中的片段)。"""
    hits = []
    for pattern, label in EXTERNAL_PATTERNS:
        for m in re.finditer(pattern, html, re.IGNORECASE):
            snippet = m.group(0)
            # 跳过 data: 内联资源，它们是合规的
            if 'data:' in snippet.lower():
                continue
            hits.append((label, snippet[:80]))
    return hits


def check_required(html):
    """返回 (通过列表, 缺失列表)，每项为 (键, 说明, 是否硬性)。"""
    passed, missing = [], []
    for key, desc, patterns, hard in REQUIRED:
        hit = any(re.search(p, html, re.IGNORECASE) for p in patterns)
        (passed if hit else missing).append((key, desc, hard))
    return passed, missing


# ============================================================
# 明文答案泄露：命中即失败
# 学生打开源码 Ctrl+F 就能搜到答案，前面做的加密就白费了
# ============================================================
LEAK_PATTERNS = [
    (r"(?<![-_\w])answer\s*:\s*['\"][^'\"\n]{1,60}['\"]", '明文 answer 字段'),
    (r"(?<![-_\w])solution\s*:\s*['\"][^'\"\n]{1,200}['\"]", '明文 solution 字段'),
    (r"(?<![-_\w])group\s*:\s*['\"][^'\"\n]{1,20}['\"]", '明文 group 字段'),
    (r"(?<![-_\w])cmd\s*:\s*['\"][^'\"\n]{1,60}['\"]", '明文 cmd 字段'),
]


def scan_leak(html):
    """扫描题库里是否还留着明文答案字段，返回 (类别, 命中片段) 列表。"""
    hits = []
    for pattern, label in LEAK_PATTERNS:
        for m in re.finditer(pattern, html):
            hits.append((label, m.group(0)[:70]))
    return hits


# ============================================================
# 3D 模式专项（硬规范 10）：检测到 .sim3d 主舞台时生效
# 原有九条对所有作品生效，3D 条款只追加校验，不替代任何一条
# ============================================================
def check_3d(html, oks, warns, fails, size_kb):
    stage_cls = r'class="[^"]*\bsim3d(?:\s|")'
    stages = len(re.findall(stage_cls, html))
    if not stages:
        return

    oks.append('检测到 3D 舞台，追加硬规范 10 校验')
    m = re.search(r'<html\b[^>]*data-3d-mode\s*=\s*["\'](css|webgl)["\']', html, re.I)
    if not m:
        fails.append('3D 舞台缺少 <html data-3d-mode="css|webgl">')
        mode = ''
    else:
        mode = m.group(1).lower()
        oks.append(f'3D 模式声明：{mode}')

    for cid, label in [
        ('sim3dView', '.sim3d-view 容器'),
        ('sim3dWorld', '.sim3d-world 场景层'),
        ('sim3dCanvas', '.sim3d-canvas 挂载点'),
        ('sim3dReset', '⟲ 视角复位按钮'),
        ('sim3dReplay', '↻ 重播按钮'),
    ]:
        if not re.search(r'id\s*=\s*["\']%s["\']' % cid, html):
            fails.append(f'缺少 3D 组件节点：{label}（#{cid}）')

    if 'sim3d-fallback' not in html:
        fails.append('3D 舞台缺少 2D 降级提示层（.sim3d-fallback）')
    if 'touch-action:none' not in html.replace(' ', '') or 'stopPropagation' not in html:
        fails.append('3D 舞台缺少手势隔离（touch-action:none + stopPropagation），拖拽会误触页面或误提交')
    print_blocks = [b.group(1) for b in re.finditer(r'@media\s+print\s*\{(.*?)\n\}', html, re.S | re.I)]
    if not any('sim3d' in b for b in print_blocks):
        fails.append('@media print 缺少 .sim3d 静态快照规则')

    if 'check3dAction' in html or 'function H(' in html:
        oks.append('3D 判分走散列校验（H / check3dAction）')
    if 'sim3dState' in html or 'Store.save()' in html:
        oks.append('3D 状态与答题进度同走暂存')
    else:
        warns.append('未见 3D 状态暂存字段（sim3dState），恢复作答时 3D 场景可能无法还原')

    if mode == 'webgl':
        if not ('t.WebGLRenderer=' in html or 'THREE.WebGLRenderer' in html):
            fails.append('WebGL 模式未见内联 Three.js 引擎，请整段内联 assets/three_inline.js（禁止 CDN）')
        if 'OrbitControls' not in html:
            warns.append('未见内联 OrbitControls，3D 场景将无法拖拽旋转')
        if 'window.SIM3D' not in html or 'window.__sim3dWebGLInit' not in html:
            fails.append('WebGL 模式缺少 SIM3D 场景构建器或 __sim3dWebGLInit 挂载钩子')
        if 'sim3d-webgl-active' not in html or 'sim3d-no-webgl' not in html:
            warns.append('未见 WebGL 激活/降级类名，静态示意层可能未被正确切换')
        if size_kb > 600:
            warns.append(f'内联 3D 引擎后单文件 {size_kb:.0f} KB 属正常范围（约 700-760 KB），仍需确认零外链')

    warns.append('3D 课件需手工验证：拖拽不误提交 / 复位与重播 / 无 WebGL 降级 / 3D 目标答案不明文 / 暂存还原')


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('-')]
    strict = '--strict' in sys.argv

    if not args:
        print('用法：python check_sim.py 路径/xxx.html [--strict]')
        return 2

    path = args[0]
    if not os.path.isfile(path):
        print(f'文件不存在：{path}')
        return 2

    html = read_html(path)
    size_kb = os.path.getsize(path) / 1024

    fails, warns, oks = [], [], []

    # ---- 1. 外部资源 ----
    ext = scan_external(html)
    if ext:
        detail = '、'.join(f'{label}（{snip}）' for label, snip in ext[:5])
        fails.append(f'存在外部资源引用：{detail}')
    else:
        oks.append('单文件离线，无外部资源引用')

    # ---- 2. 必备要素 ----
    passed, missing = check_required(html)
    for key, desc, _ in passed:
        oks.append(desc)
    for key, desc, hard in missing:
        if hard:
            fails.append(f'缺少必备要素：{desc}')
        else:
            warns.append(f'建议补充：{desc}')

    # ---- 3. 明文答案泄露 ----
    leak = scan_leak(html)
    if leak:
        detail = '、'.join(f'{label}（{snip}）' for label, snip in leak[:4])
        fails.append(f'答案明文泄露：{detail}')
    else:
        oks.append('题库中无明文答案字段')

    # ---- 3.1 编辑器导出残留（全局拦截） ----
    if '/page/page_comm/inject.js' in html:
        fails.append('存在低代码编辑器注入脚本 /page/page_comm/inject.js，离线打开会 404 且违反零外链')
    if 'data-page-node-id' in html:
        fails.append('存在编辑器导出残留属性 data-page-node-id，应清理')

    # ---- 3.2 3D 模式专项（检测到 .sim3d 时生效） ----
    check_3d(html, oks, warns, fails, size_kb)

    # ---- 4. 体积粗查 ----
    if size_kb < 8:
        warns.append(f'文件仅 {size_kb:.1f} KB，内容可能过薄（同类作品一般 40-90 KB）')

    # ---- 输出 ----
    print('=' * 56)
    print(f'仿真实训室自检 —— {os.path.basename(path)}')
    print(f'文件大小：{size_kb:.1f} KB')
    print('=' * 56)
    for item in oks:
        print(f'  [通过] {item}')
    for item in warns:
        print(f'  [提醒] {item}')
    for item in fails:
        print(f'  [失败] {item}')
    print('-' * 56)
    print(f'结论：{len(oks)} 项通过，{len(warns)} 项提醒，{len(fails)} 项失败')

    if fails:
        print('请先修掉「失败」项再交付。')
        return 1
    if warns and strict:
        print('严格模式下「提醒」项也需处理。')
        return 1
    print('交付形态检查通过。仍需手工验证六种情形：')
    print('  登录与换人 / 全对满分 / 全错 0 分 / 半关导出有分 / 关页面重开恢复 / 全部完成后暂存清空')
    return 0


if __name__ == '__main__':
    sys.exit(main())
