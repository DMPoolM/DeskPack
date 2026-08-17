<p align="center">
  <a href="./README.md"><b>中文</b></a> · <a href="./README.en.md">English</a>
</p>

<p align="center">
  <img src="assets/deskpack.png" alt="DeskPack" width="96" />
</p>

<h1 align="center">DeskPack · 桌面工作包</h1>

<p align="center">
  打包并恢复 Windows 虚拟桌面上的工作状态:应用窗口、文件夹、Office 文档、
  VS Code 工作区、浏览器标签页与 Windows Terminal。
</p>

<p align="center">
  <img src="https://img.shields.io/badge/DeskPack-0.1.2-1f6b4f" alt="DeskPack 版本" />
  <img src="https://img.shields.io/badge/扩展-0.1.3-1f6b4f" alt="浏览器扩展版本" />
  <img src="https://img.shields.io/badge/Windows-11-blue" alt="Windows 11" />
  <img src="https://img.shields.io/badge/Python-3.9-blue" alt="Python 3.9" />
  <img src="https://img.shields.io/badge/测试-50%20passed-brightgreen" alt="测试状态" />
  <img src="https://img.shields.io/badge/许可证-MIT-blue" alt="许可证" />
</p>

## 简介

学习或工作时,我们常为不同科目、作业和项目建立多个 Windows 虚拟桌面,并打开
大量应用、文件夹和网页。阶段结束后,长期保留全部窗口和虚拟桌面既占用资源,也
容易分散注意力。

DeskPack 把当前(或全部)虚拟桌面上的工作状态保存为本地 `.wspack` 工作包,让你
可以放心关闭不再使用的环境,之后一键恢复或回顾当时的上下文。每个工作包保留
最近 10 次修订,支持附件入包、跨机器路径重定位与外部包导入安全检查。

- **主程序**:Python 3.9 + PySide6,portable 免安装交付,中文界面,驻留托盘
- **浏览器扩展**:Edge / Chrome Manifest V3,经 Native Messaging 与主程序通信
- **存储**:本地未加密 ZIP;不保存 Cookie、密码与浏览器登录数据

## 核心特性

**捕获**

- 当前虚拟桌面或全部虚拟桌面;保存窗口位置、显示器、虚拟桌面、Z 顺序、启动参数与可识别资源路径
- 顶层可见窗口自动分类:Explorer、Word/Excel/PowerPoint、VS Code、Windows Terminal、Edge/Chrome 与通用应用
- 浏览器窗口的标签页、顺序、活动标签、固定标签与标签组
- Windows Terminal 的窗口、标签、Profile、PowerShell 工作目录、标签顺序与活动标签
- 文件默认只保存原路径,可选将文件副本放入工作包(SHA-256 去重)

**恢复**

- 优先复用已打开的匹配窗口或标签页,只创建缺失项
- 高分屏按显示器 DPI 换算坐标,恢复定位不偏移
- 目标虚拟桌面已删除时不静默降级,进入用户确认流程
- 缺失的程序、文件和目录可逐个重新定位

**安全**

- 未加密 ZIP + 临时文件原子替换 + `.bak` 备份,每个包保留最近 10 次修订
- 拒绝路径穿越、绝对路径条目、符号链接、重复条目、异常压缩比与过大内容
- 外部导入包检查高风险启动器;信任记录绑定工作包 SHA-256,文件被修改后恢复前必须重新确认
- 所有程序以独立 executable + argv 启动,不使用 shell
- 单实例运行:重复启动会激活已有窗口,不会产生第二个实例和多余托盘图标
- 浏览器链路仅使用当前用户命名管道,不开放 HTTP/WebSocket 端口

## 支持的应用程序

| 类型 | 能力 |
| --- | --- |
| Explorer | 通过 Shell COM 捕获与恢复目录路径(不恢复标签页分组) |
| Word / Excel / PowerPoint | 通过 Office COM 按 HWND 绑定文档,保存真实绝对路径与未保存状态 |
| Windows Terminal | 捕获窗口、标签、Profile、PowerShell 目录、顺序与活动标签,安全恢复并定位 |
| VS Code | 捕获程序参数与可识别的文件夹/工作区路径 |
| Edge / Chrome | 标签页、顺序、活动/固定标签、标签组与窗口归属;恢复时复用已打开 URL |
| QQ 等通用应用 | 保存可执行文件、参数、工作目录与窗口位置 |

> JetBrains、WPS、EndNote、Obsidian、Anaconda/Jupyter、WinSCP 暂不适配,
> 其中后四项列入下一批候选。

## 快速开始

### 1. 下载并运行(免安装)

从 [Releases](https://github.com/DMPoolM/DeskPack/releases) 下载
`DeskPack-<版本>-portable-win64.zip`,解压后直接运行 `DeskPack.exe`。

- 绿色便携,无需安装;默认工作包库位于 `%USERPROFILE%\Documents\DeskPack`
- 程序未签名,首次运行如被 SmartScreen 拦截,点击“更多信息”→“仍要运行”
- 关闭主窗口后程序驻留托盘,以保持浏览器连接;重复启动只会激活已有窗口,不会多开

### 2. 安装浏览器扩展(可选,保存浏览器标签页需要)

1. 在 Edge 打开 `edge://extensions`(或 Chrome 打开 `chrome://extensions`),开启“开发者模式”
2. 选择“加载解压缩的扩展”,指向解压目录中的 `browser_extension`
3. 回到 DeskPack,点击工具栏电脑图标“注册浏览器连接”
4. 重新加载扩展或重启浏览器,直到 DeskPack 显示浏览器已连接

需要保存本地网页或 `file://` 页面时,在扩展详情页开启“允许访问文件网址”。

### 3. 保存与恢复

1. 输入工作包名称,选择“当前虚拟桌面”或“所有虚拟桌面”,填写上下文说明
2. 点击“仅保存”或“保存并关闭”,在预览中排除不需要的窗口
3. 恢复时在左侧选择工作包并点击恢复,按提示处理桌面缺失与路径重定位

> 从源码构建请见 [构建与测试](#构建与测试)。

## 架构

```text
PySide6 主程序
  |-- Win32 / psutil:窗口、进程、显示器与位置
  |-- pyvda:查询并移动到现有虚拟桌面
  |-- Shell/Office COM:Explorer 与 Office 资源语义
  |-- Terminal 状态/设置:标签、Profile、PowerShell 目录与安全 wt 参数
  |-- .wspack:manifest、修订、说明与可选附件
  |
  `-- 当前用户命名管道
        `-- DeskPack Native Messaging Host
              `-- Edge / Chrome Manifest V3 扩展
```

主要模块:

| 文件 | 职责 |
| --- | --- |
| `models.py` | 工作包、窗口、浏览器与恢复报告模型 |
| `package_io.py` | ZIP 读写、安全校验、修订与附件管理 |
| `platform_win.py` | Win32 窗口、显示器、DPI 与坐标处理 |
| `virtual_desktops.py` | 虚拟桌面查询、解析与窗口移动 |
| `adapters.py` | Explorer、VS Code 与通用应用识别 |
| `office_adapter.py` | Word/Excel/PowerPoint COM 捕获、匹配与复用 |
| `terminal_adapter.py` | Terminal 状态、Profile、配置、预检与安全命令构造 |
| `capture.py` / `restore.py` | 捕获与恢复编排(按项容错) |
| `native_messaging.py` | Native Messaging 帧、Host 与注册表注册 |
| `browser_bridge.py` | 命名管道服务与浏览器资源转换 |
| `tasks.py` | 后台任务封装,避免阻塞 Qt 主线程 |
| `ui.py` | 中文主窗口、预览、工作包库与托盘 |
| `browser_extension/background.js` | 标签页、分组与浏览器窗口操作 |

工作包内部结构(schema v2,兼容读取 v1):

```text
manifest.json
context.md
revisions/<revision-id>.json
assets/<sha256>/<filename>
```

## 行为边界

- 不自动创建已经消失的虚拟桌面;恢复前提示改到当前桌面或取消
- 不保存 PDF 页码、视频播放进度与应用内部编辑位置
- Terminal 不保存命令、输出、历史、环境变量与运行任务
- 不保存 Cookie、密码、登录令牌、无痕窗口与浏览器内部页面
- 工作包是未加密 ZIP,不要在上下文说明或入包文件中保存秘密信息

## 构建与测试

```powershell
python -m pytest -q -p no:cacheprovider
node --check browser_extension\background.js
.\build.ps1
```

`build.ps1` 会安装锁定依赖、运行测试、检查扩展 JavaScript 语法、清理旧产物、
执行 PyInstaller、复制浏览器扩展并运行冻结版 `--self-test`(含离屏 UI 冒烟)。
解释器可通过 `-Python 'E:\Anaconda\envs\codeagent\python.exe'` 或环境变量
`DESKPACK_PYTHON` 指定,输出到:

```text
dist\DeskPack\
  DeskPack.exe
  browser_extension\
  _internal\
```

开发模式运行:

```powershell
pip install -e .
python -m deskpack
```

> 开发模式不能把 Python 解释器注册为 Native Host,浏览器连接必须从构建后的
> EXE 注册。

依赖锁文件由 `tools/make_lock.py` 生成(钉住全部传递依赖并排除 extras),
应用图标由 `tools/make_icon.py` 生成到 `assets\deskpack.ico`。
版本号以 `src/deskpack/__init__.py` 为单一来源。

## 路线图

- 在 Edge 中完成扩展捕获实机测试,扩大 Chrome 的恢复、关闭与多 Profile 测试
- 工作包修订历史选择与单修订恢复界面
- 更明确的跨机器批量路径映射规则
- 评估下一批工具:EndNote、Obsidian、Anaconda/Jupyter、WinSCP
- 更深层状态:PDF 页码、Office 编辑位置、PowerPoint 当前幻灯片
- 安装包、代码签名、自动更新与扩展正式分发流程
- 多显示器、不同 DPI、桌面删除与浏览器多窗口的自动化集成测试

## 参考项目

本项目在调研阶段参考了以下项目,仅作实现思路参考,DeskPack 为独立实现:

- [PersistentWindows](https://github.com/kangyu-california/PersistentWindows) — 窗口位置恢复
- [Docksy](https://github.com/bozokopic/docksy) — 应用与浏览器工作区保存

## 许可证

本项目采用 [MIT License](LICENSE) 开源,版权归 Fanze Meng 所有。
