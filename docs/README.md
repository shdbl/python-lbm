# 构建 `python_lbm` 文档

本目录包含 Sphinx、MyST Markdown 和 PyData Sphinx Theme 使用的文档源文件。构建结果放入 Git 忽略的 `build/` 或 `dist/`，避免把 HTML、缓存或搜索索引加入源码提交。

## 环境与依赖

在仓库根目录执行命令。使用已安装项目运行时依赖和 Sphinx 工具链的 Python 环境。若 `python` 指向了其他环境，请在命令中改用目标解释器的完整路径。

```powershell
python -m pip install -r docs/requirements-docs.txt
```

## 构建 HTML

以下命令会把完整 HTML 站点生成到仓库内的 `build/python_lbm-docs/` 目录。

```powershell
$docsOutput = Join-Path $PWD.Path 'build\python_lbm-docs'
python -X utf8 -m sphinx -E -b html docs $docsOutput
```

本地预览可从仓库根目录启动静态服务器。

```powershell
$docsOutput = Join-Path $PWD.Path 'build\python_lbm-docs'
python -X utf8 -m http.server 8000 --directory $docsOutput
```

然后打开 `http://127.0.0.1:8000/`。重新构建后刷新浏览器即可查看变更。

## 构建 Windows 离线发行包

完成 `dist/python_lbm/` 中的 wheel 构建后，在仓库根目录执行：

```powershell
python -X utf8 -m sphinx -W -E -b html docs dist/windows/python-lbm-Windows/manual
python tools/package_windows.py
```

ZIP 与解压目录均位于 `dist/windows/`。

## 文档维护

- 用户页面按入门、教程、操作指南、用户指南、参考和科学验证组织。首页的 `index.md` 维护站点导航。
- `docs/README.md` 是维护者说明，已从公开导航排除。
- Python 示例只使用公开 API。命令、字段、默认值、单位和限制应与代码及测试一致。
- 页面之间使用相对链接。提交前完整构建，并处理文档目录内可修复的链接、toctree 和解析警告。
- 新增 API 参考时，先确认构建环境能导入目标模块。当前构建配置会把仓库根目录加入 Python 搜索路径。
- 用户文档不记录内部任务编号、协作过程或开发日志。
