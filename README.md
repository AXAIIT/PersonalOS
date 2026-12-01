# PersonalOS

个人网站方案见 [PersonalOS_个人网站方案.md](./PersonalOS_个人网站方案.md)。当前可在 Windows 本地验证 Django、Wagtail、SQLite 和 Waitress 的运行环境。

## 准备本地环境

在项目根目录打开 PowerShell，使用 Windows x64 Python 3.13 创建虚拟环境。下面直接调用项目解释器，无需激活环境或修改 PowerShell 执行策略。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c requirements-windows-py313.lock
```

虚拟环境使用创建它的基础 Python，自行管理项目依赖。保留基础解释器；移动项目或更换 Python 后请重建虚拟环境。Git 管理依赖清单，虚拟环境、SQLite 数据和上传文件保存在本机。

## 验证启动

```powershell
.\.venv\Scripts\python.exe scripts\check_environment.py
```

验证脚本创建临时 Wagtail 项目，检查依赖、执行 SQLite 迁移并用 Waitress 在回环地址启动服务。首页和后台登录页均返回 HTTP 200 后，脚本关闭服务并清理临时站点。此过程只使用临时数据库。
