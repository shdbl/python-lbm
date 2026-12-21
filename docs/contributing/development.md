# 开发指南

本页介绍如何在源码树中运行测试、检查原生扩展和构建文档。普通用户安装与运行请看[安装](../getting-started/installation.md)和[快速开始](../getting-started/quickstart.md)。

## 开发环境

在包含 `pyproject.toml` 的仓库根目录执行命令。项目要求 64 位 Windows Python 3.9–3.12。请先激活安装了项目依赖的环境，再运行测试或命令行工具。

```powershell
python -m pip install -r requirements.txt
```

仓库自带 T42 配套样本数据，足以运行大部分测试。少数历史回归测试需要额外的原版 LBM 参考输入或输出归档（例如仓库上级目录的 `input/`、`output/` 和 `CHECKSUMS.md5`）；缺少这些材料时，相关测试会自动跳过。这些材料不随 wheel 分发，也不应提交到 Git。

## 测试与数值验证

在仓库根目录运行单元测试。

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
python -X utf8 -W error -m unittest discover -s tests -q
```

- 修改后至少运行受影响模块的测试；条件允许时合并前运行完整单元测试。
- `python_lbm.verify` 只适用于持有历史校验清单与归档夹具的本地源码树。它读取仓库上级的 `CHECKSUMS.md5` 和历史夹具，安装后的 wheel 不包含这些材料；缺少材料时会给出明确错误。
- 修改数值代码时保留已有基准和容差，不通过放宽阈值掩盖失败。区分格式一致性、数值回归和物理验证。
- 原生 C++ 核需重建后才与 Python 入口一致。构建并检查扩展的命令如下。

  ```powershell
  python -m python_lbm native build
  python -m python_lbm native check
  ```

- 历史或重型集成测试可能较慢，也可能需要额外夹具。记录实际运行的命令、环境和结果，不把快速子集的结果表述为完整验证。

## 原生构建与 wheel

```powershell
# 检查当前环境和配套示例数据
python -m python_lbm native check
python -m python_lbm data verify
# 就地构建当前解释器的 _core 扩展
python -m python_lbm native build
# 使用 uv 与 C/C++ 工具链构建 python_lbm 与 python-lbm-data wheel
python -m python_lbm native wheel --out-dir dist/python_lbm
python tools/build_data_package.py --out-dir dist/python_lbm
```

- `python_lbm` wheel 只包含运行时 `python_lbm`、配置 schema 和原生扩展，不包含测试、工具、报告、试验配置或历史夹具；自制 NOAA NCEP/ETOPO5 示例数据由独立纯数据包 `python-lbm-data`（`packaging/python-lbm-data/`）随依赖自动安装。
- wheel 的 Python 标签必须匹配目标解释器。当前预构建 wheel 面向 Windows x86-64 的 CPython 3.9–3.12。其他平台和版本需单独构建并验证。
- 交付前建议在仓库外的独立虚拟环境安装 wheel，检查 `import python_lbm`、`native check`、高层 API、CLI 和一个使用显式输入路径的短试验。
- 修改 C++ 代码后，分别验证 Python 与 C++ 后端结果，并覆盖线程和重启相关测试。

构建源码包并检查其内容：

```powershell
python -m build --sdist --outdir dist/sdist
python -m twine check dist/sdist/*
```

## 构建文档

文档使用 Sphinx、MyST Markdown 和 PyData Sphinx Theme。依赖与构建方式见 `docs/README.md`。在仓库根目录运行：

```powershell
$docsOutput = Join-Path $PWD.Path 'build\python_lbm-docs'
python -X utf8 -m sphinx -E -b html docs $docsOutput
```

- 构建产物放入 Git 忽略的 `build/` 或 `dist/`，避免保留在 `docs/` 下。
- 新增页面后更新 `docs/index.md` 的 toctree，并运行完整构建检查链接和引用。
- API 参考使用 `autodoc` 或 `autosummary` 前，确认当前 Python 环境可以导入目标模块。
- 文档示例中的命令、字段、单位、默认值和错误边界应与代码及验证报告一致。

## 仓库约定

- 历史输入、输出和源码归档保持只读，不纳入常规代码变更。
- 保持默认数值路径和既有测试行为。新增行为应有明确配置入口，并覆盖正常、边界和错误情况。
- 用户文档只描述公开入口和可复现示例。历史验证结果应注明条件并链接到相应报告。
- API、配置或文件格式变化时，同步检查 schema、参数参考、格式说明、错误信息、恢复兼容性和对应测试。
- 发现文档与实现不一致时，先用源码、测试或小示例确认行为，再修正文档。未完成或未验证的能力不要写成已支持。

## 相关文档

- [目录结构与结果文件](../getting-started/project-structure.md)
- [文件格式](../reference/formats.md)
- [API 参考](../reference/api/index.md)
- [原版 Fortran 映射](../science/fortran-map.md)
- [参数参考](../reference/parameters.md)
