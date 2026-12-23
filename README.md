# 影像与电生理工作站

**架构状态：首轮评审草案，尚无团队批准的基线。** 本目录含产品调研和架构讨论材料。团队评审后，以受保护主分支上的本文及对应版本的规则为共同入口。分享时发送主分支链接，引用某次结论时发送固定提交链接。

**首版工作台采用 Python、PySide6、Qt Widgets 与原生停靠框架，影像使用 VTK，波形使用 PyQtGraph。** 预留局部 C++ 扩展。详见[主体技术路线](architecture/ADR-002.md)、[工作台与团队构建决策](architecture/ADR-003.md)和[技术选型与验证表](docs/design/09-technology.md)。

## 当前可运行版本

0.18.1 将「电极与 SEEG → 提取候选」的外部 CT 默认高亮阈值改为 2300，合成示例仍为 2500。这里使用原图灰度单位，可按序列修改。该值只用于候选搜索。

[Image Lead 0.18.0 多区域三维建模与复查](docs/iteration-06.md)支持多个区域同屏、逐层显隐调色、跟随 MRI 十字线剖切、触点归属、区域重叠比较和交并差。可保存复查视图和导出 STL 或 OBJ 模型包。进入「结构模型 → 新建建模示例」即可试用。沿用项目格式 5，仅适用于研究。详见[建模与复查架构决策](architecture/ADR-007.md)。

## 早期版本与基础操作

[Image Lead 0.17.0 电极、信号与影像联合复核](docs/iteration-05.md)新增 CT 触点编辑、相邻双极与平均参考、窗口滤波、功率谱、时频图、事件叠加、联合证据重放、HTML 报告、三维测距和区域掩膜。点击「电极与 SEEG → 新建电极示例」试用。首次保存新功能数据前请备份整个项目目录，写入后升级至格式 5。仅供研究。详见[电极及区域架构决策](architecture/ADR-006.md)。

[Image Lead 0.11.0 脑源估计与试用](docs/iteration-04.md)支持从头皮 EEG 事件计算单偶极子空间候选，比较实测与拟合电位，关联到 MRI 和复核记录。启动后选择 E04「脑源练习」并点击「计算脑源」。首次关联结果前请备份旧项目。仅供研究，未经临床验证。见[方法和设计取舍](architecture/ADR-005.md)。

[Image Lead 0.10.0 配准融合试用与验收](docs/iteration-03.md)支持多序列项目、CT 与 MRI 刚性配准、切面对照、研究标记与通道关联、三维投影、版本复核和快照导出。启动后可保存合成示例练习。向旧项目添加补充序列前请备份整个项目目录。仅供工程研究。详见[配准与序列预检决策](architecture/ADR-004.md)。

[Image Lead 0.6.0 联合复核试用与验收](docs/iteration-02.md)包含连续 EDF 浏览、采样点标记、事件与影像联动、三维阈值表面、复核快照和研究摘要导出。在示例工作区点击“保存示例项目”可创建本地练习副本。首次向旧项目写入 EEG 会升级项目格式，请事先备份。

[Image Lead 0.1.0 试用与验收](docs/iteration-01.md)涵盖新建项目、导入单个三维 NIfTI、三切面联动与保存重开。启动时使用内置合成体模。仅供工程研究，未经临床验证。

## 新成员从这里开始

在 Windows x64 的可信仓库副本中，使用带 pip 的 64 位 Python 3.10 或更高版本运行 `python -I tools/team.py`。脚本创建隔离环境并执行检查。IDE 选择 `.venv\Scripts\python.exe`。

执行 `.\.venv\Scripts\python.exe -I src/bootstrap/main.py` 启动桌面工作台。执行 `python -I tools/team.py build` 生成 Windows ZIP。仓库启用 [Windows desktop 工作流](.github/workflows/windows-desktop.yml)后，面向 main 的 PR 和 main 更新将使用相同命令构建，在对应运行的 Artifacts 下载。详见[团队环境与构建手册](docs/team-environment.md)。

[按顺序评审设计](docs/design/README.md)可从用户操作追踪到模块边界、数据、接口、运行、技术选择和验收用例，附合成样例与设计检查。

## 先看职责，再看源码依赖

下图每条实线都表示使用公开能力，省略次要关系。F 通过接口提供实现。字母代表模块组，图的上下位置不表达执行顺序。代码包边界见 [Python 检查规则](architecture/rules.json)。

```mermaid
flowchart TD
  A[A 工作台] --> C[C 可视化]
  A --> G[G 应用用例与流程]
  G --> B[B 专业业务]
  G --> E[E 计算]
  G --> H[H 采集]
  G --> I[I 身份与协作]
  G --> D[D 数据与公共契约]
  B --> D
  C --> D
  E --> D
  H --> D
  I --> D
  F[F 基础设施] -.实现接口.-> D
```

建议将专业规则放在 B，G 协调 B 与 E。领域规则不直接启动计算进程。旧图中的 B→E 表示专业功能需要计算能力，不授权领域代码直接导入执行器。此取舍需首轮评审确认。

| 阅读目的 | 讨论稿 |
|---|---|
| 产品范围与首版验收 | [01 业务流程](docs/01-工作站业务与架构.md) |
| 进程、存储、故障恢复 | [02 技术架构](docs/02-技术架构评审.md) |
| 工作台和工作流 | [03 A、G](docs/03-工作台与应用协调.md) |
| 视图与交互 | [04 C](docs/04-可视化框架评审.md) |
| 算法、设备与协作 | [05 E、H、I](docs/05-计算采集与协作.md) |
| 医学业务、平台与存储 | [06 B、D、F](docs/06-专业业务平台核心与基础设施.md) |

## 团队操作

**当前使用[个人仓库演练流程](docs/08-个人仓库演练.md)**。文档 07 的多人批准规则留待团队接入。截图库及第三方手册保留在本地，01、04 中的本地截图链接仅在有原素材的工作区可用。

- [团队协作与审批](docs/07-团队协作与审批.md) · [架构决策模板](architecture/ADR-template.md) · [AI 开发约定](AGENTS.md)
- [代码评审模板](.github/pull_request_template.md) · [负责人配置示例](.github/CODEOWNERS.example) · [持续集成检查](.github/workflows/architecture.yml)
- 在仓库根目录执行 `python tools/check_arch.py` 和 `python -m unittest discover -s tests -v` 检查架构与文档。在已同步的 Windows 工作区执行 `python -I tools/team.py check` 还会运行桌面回归测试和应用自检。
