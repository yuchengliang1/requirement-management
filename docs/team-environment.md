# 团队开发环境与 Windows 统一构建

[仓库首页](../README.md) · [决策 ADR-003](../architecture/ADR-003.md) · [Windows 工作流](../.github/workflows/windows-desktop.yml) · [选型与验证](design/09-technology.md)

**同一提交使用同一套开发依赖。测试人员从同一次 GitHub Actions 运行下载同一个 ZIP。** 每个人可以独立切换分支和使用自己的编辑器。无需共享虚拟环境文件夹、账号或远程桌面。

## 1　新成员第一次开发

使用 Windows x64、Git 和可运行 pip 的 64 位 Python 3.10 或更高版本启动引导脚本。系统 Python 仅用来创建环境，不必与项目的 Python 版本一致。在可信的仓库副本根目录执行下列命令。首次联网下载工具、解释器和依赖需要一些时间。

~~~powershell
python -I tools/team.py
~~~

成功时能看到单元测试通过及 Desktop self-test OK。将 IDE 的解释器指向 `.venv\Scripts\python.exe`。拉取代码或切换分支后重新运行同一命令。无需激活已有 Conda 环境。项目专用 .venv 在同步时会移除未声明的包，已有其他用途的 .venv 请保留，另用独立的仓库副本。

| 目的 | 从仓库根目录运行 |
|---|---|
| 首次创建、更新到当前锁、执行测试 | `python -I tools/team.py` |
| 离线核对已安装环境并运行测试，不修复漂移 | `python -I tools/team.py check` |
| 启动 MRI 工作台 | `.\.venv\Scripts\python.exe -I src/bootstrap/main.py` |
| 独立检查合成波形与组件集成 | `.\.venv\Scripts\python.exe -I tools/desktop_probe.py` |
| 复现 Windows 构建，输出到 outputs/windows | `python -I tools/team.py build` |
| 维护者改变依赖声明后刷新锁并验证 | `python -I tools/team.py lock` |

[团队脚本](../tools/team.py)只在仓库的 local 和 .venv 管理工具及运行环境。构建物写入 outputs。三处均已从 Git 排除。开发、核对和构建均执行原架构检查、单元测试以及离屏桌面自检。环境脚本不会替你提交或推送代码。

## 2　如何知道大家用的是同一套环境

| 项目 | 唯一依据 |
|---|---|
| 项目 Python 补丁版本 | [.python-version](../.python-version)，首版为 CPython 3.12.16 x64 |
| 工具引导 | [uv 的 Windows 版本与包哈希](../tools/uv-windows.txt) |
| 直接依赖、Python 兼容范围、平台和工具版本约束 | [pyproject.toml](../pyproject.toml) |
| 全部解析版本和发行包哈希 | [uv.lock](../uv.lock) |
| 检查与打包 | [开发入口](../tools/team.py)、[验证程序](../tools/desktop_probe.py)、[构建入口](../tools/build_windows.py) |

当前组合为 PySide6 Essentials 6.8.3、VTK 9.3.1、PyQtGraph 0.14.0、NumPy 1.26.4 和 NiBabel 5.4.2。操作系统补丁、显卡、驱动、屏幕缩放和 IDE 可以有差异。涉及性能与三维显示时在约定的目标机复测。

## 3　谁生成测试包

1. 开发者提交到面向 main 的 PR。创建、重新打开、追加推送或转为可审阅时触发 Windows desktop。一次推送包含多个提交时，验证该次更新的合并结果。原有 architecture 作业继续独立运行。
2. GitHub 托管的 Windows x64 作业在干净副本执行同一条 build 命令。锁不匹配、架构检查、测试、打包或解压自检失败都会阻止上传。PR 作业只读仓库，不使用发布密钥。
3. 在 PR 的 Checks 或 GitHub Actions → Windows desktop 打开对应运行。核对运行号、提交与 SHA-256，从 Artifacts 下载 ImageLead- 开头的 ZIP，版本取自 pyproject.toml，保留期设为 7 天。解压整个目录后运行 ImageLead.exe，保留旁边的 _internal 文件夹。
4. 合并到 main 后自动重建。工作流进入默认分支后也可从 Actions 手动触发。团队验收记录使用 main 运行链接、提交号和压缩包摘要，避免混用个人打包结果。PR 构建清单额外区分作者提交 prHead 和实际检出的合并提交 commit。

用 PowerShell 对下载的 ZIP 运行 `Get-FileHash -Algorithm SHA256 -LiteralPath .\文件名.zip`，将结果与该次运行摘要比较。包内 build-info.json 列出版本、依赖、锁摘要、提交号和运行编号。相同配置可重建环境，构建时间、宿主系统等会影响包字节。需要完全一致的文件时，共享同一次运行的产物。

## 4　变更、异常与回退

- **新增依赖**时先写明用途、目标模块、许可和替代方案。更改 pyproject.toml 后运行 lock，检查 uv.lock 的直接与间接变化，将声明和锁放在同一 PR。普通同步和 CI 使用锁定模式，禁止在 CI 里自动更新锁。
- **核对失败**时先确认双方提交号，再运行同步命令。声明和锁本身不一致时由改动发起者修复。环境版本升级需要同时验证从空目录安装和已有副本升级。失败时恢复上一组已通过的配置与锁，再同步。
- **只有本地通过**时以 Windows 作业日志为排查依据。记录失败步骤、提交、锁摘要和合成复现数据。原有个人自审流程不变，第一次远端验证后可将 windows-desktop 加入必需检查，仓库文件本身不设置分支保护。
- **公开仓库**的工作流只接收可公开的代码和合成样例。构建物也按公开内容处理。禁止加入患者数据、个人配置、令牌或未经授权素材。只运行自己信任且已审阅的提交所产生的程序。

## 5　打包与验收范围

0.17.0 新增[电极和 SEEG 工作流](../tests/desktop/test_depth.py)与[信号分析和影像区域](../tests/desktop/test_exploration.py)回归。构建出的程序还要能独立生成电极项目、重放联合快照、显示时频图、导出图文报告并完成掩膜往返。详见[试用手册](iteration-05.md)。

0.18.0 增加[多区域三维建模测试](../tests/desktop/test_structures.py)。应用自检在解压后运行 CPU 投影，提取带边界补零的等值面，并导出 STL 与 OBJ 包。支持[合成建模试用](iteration-06.md)，沿用原依赖版本。

0.11.0 新增[头皮 EEG 脑源估计回归](../tests/desktop/test_source.py)。打包自检从合成 EDF 重算 E04，并检查关联结果在重新打开后仍可读取。使用方式见[脑源估计手册](iteration-04.md)。

目前打包 [Image Lead 工作台](../src/bootstrap/main.py)。保留 [ImageLead-EnvCheck](../tools/desktop_probe.py) 作为独立环境检查。构建过程运行[影像](../tests/desktop/test_mri.py)、[信号](../tests/desktop/test_edf.py)、[复核](../tests/desktop/test_review.py)、[窗口联动](../tests/desktop/test_joint.py)、[配准和序列](../tests/desktop/test_registration.py)及[融合交互](../tests/desktop/test_fusion_ui.py)回归测试，并在压缩包解压后运行[应用自检](../src/bootstrap/verify.py)。具体操作见[配准融合试用手册](iteration-03.md)和[联合复核试用手册](iteration-02.md)。

当前预览包未签名，不收集 Matplotlib。后续功能如需使用它应调整构建脚本。对外部署前还需用无开发工具的目标机验证启动、保存重开、版本回退，并复核许可和签名。

操作参考可查阅 [uv 锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/)、[PyInstaller 打包模式](https://pyinstaller.org/en/stable/operating-mode.html) 和 [GitHub Actions 构建物](https://docs.github.com/en/actions/using-workflows/storing-workflow-data-as-artifacts)。
