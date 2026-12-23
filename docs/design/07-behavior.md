# 07　动态行为｜按一次操作走查系统

[目录](README.md) · 上一步 [06 接口](06-interfaces.md) · 下一步 [08 运行与部署](08-runtime.md)

时序图中实线箭头是调用，虚线箭头是响应或异步通知。下列 ID 对应 [需求与验收](02-functions.md)。界面动作通过 A4 调用 G1，图中将共同承担一次操作的组件合并为参与者。

## 1　R01–R03　预检、确认和首次显示

~~~mermaid
sequenceDiagram
  actor U as 准备者
  participant A as 工作台
  participant G as G1 用例
  participant X as D7 与 F3
  participant B as B1 B2 B3
  participant W as D5 提交入口
  participant C as 三切面
  U->>A: 选择项目和检查
  opt 新项目
    A->>G: P01 创建
    G-->>A: 项目引用和初始提交序号
  end
  A->>G: P02 打开
  G-->>A: 项目会话
  A->>G: P03 预检
  G->>X: 只读解析与计算摘要
  X-->>G: 原始信息与规范描述
  G->>B: 检查归属、方向、单位和段
  alt 冲突或不支持
    G-->>A: 返回隔离原因，不生成正式引用
  else 输入可确认
    G-->>A: ticket、摘要和绑定预览
    U->>A: 确认归属
    A->>G: P04 绑定预检票据
    G->>X: 重新核实来源与摘要
    alt 来源已改变
      G-->>A: STALE，重新预检
    else 一致
      G->>W: P15 提交资产、空间与修订
      W-->>A: P16 提交后通知
      W-->>G: Receipt
      G-->>A: 返回影像修订
      A->>C: P05 核对空间描述后绑定场景
      C->>X: P06 获取三个平面
      X-->>C: 像素、空间映射与请求号
    end
  end
~~~

**首次验收**要求导入前的预览不改变项目。成功时通知与回执可能先后颠倒，按提交序号去重。一次十字线移动按同一世界坐标生成三个平面。局部调窗只更新绘制，禁止产生 P15 调用。切面返回时再次核对视口请求号。

## 2　R04–R06　时间和空间联动

~~~mermaid
sequenceDiagram
  participant A as A5 选择上下文
  participant V as C3 C5 C7
  participant G as G1 联合查询
  participant B as B4 B6
  participant D as D2 D3 D7
  A->>V: 选择号 41，清除旧标记
  A->>G: 经 A4 调 P10 选择 E01
  G->>B: 读取事件区间和直接、组级关联
  B-->>G: E01 和 L01、L04
  par 时间窗口
    V->>D: 按已知事件区间调 P07
    D-->>V: 带请求号的样点
  and 空间位置
    G->>D: P08 使用指定变换逆向映射
    D-->>G: 连续体素位置或失败原因
  end
  alt 用户已切换至 E02
    A->>V: 选择号 42，撤下旧关联
    G-->>A: 经 A4 返回选择号 41
    A->>A: 拒绝旧响应并释放载荷
  else 仍选择 E01
    G-->>A: 经 A4 返回映射和证据
    A->>V: 仅更新同组订阅视图
    V->>D: P06 读取交点对应的切面
  end
~~~

时间窗口可由已有事件表行启动。若表中没有精确区间，等待 P10 返回后再读。切换到 E02 同步发起新的查询。无标记时底图可以保留，上一事件的指示、属性、被选择的候选必须清空。未完成同版本显示时禁用基于当前画面的快照操作。视图同步不能反向产生新的用户操作。

## 3　R07–R08　复核与快照

~~~mermaid
sequenceDiagram
  actor U as 复核者
  participant G as G1
  participant B as B4 与 B8
  participant P as 项目提交端口
  participant E as E 任务
  U->>G: P11 指定事件版本、意见和理由
  G->>B: 校验目标和先前意见
  G->>P: P15 提交意见及审计
  alt 预期修订不一致
    P-->>G: CONFLICT
    G-->>U: 保留草稿，查看新版本
  else 记录成功
    P-->>G: reviewId 和回执
    U->>G: P12 选取关联和当前显示配置
    G->>B: 核对引用和范围，建立快照
    G->>P: P15 独立事务再检查版本
    P-->>G: snapshotId 或冲突
    opt 快照已冻结且可导出
      U->>G: P13 研究导出
      G->>E: P14 提交固定快照及目标
      E-->>G: 状态和输出摘要
      G-->>U: 呈现导出版本和历史标识
    end
  end
~~~

P11 成功但 P12 失败时，不能删除已经生效的复核记录，也不能生成夹杂新旧修订的快照。用户可重读后重新选择。P13 重试不能覆盖他人目标文件。

## 4　数据流　实线传递数据或稳定引用

~~~mermaid
flowchart LR
  N[三维影像] --> V[体素与空间定义]
  R[单段记录] --> W[样点与通道描述]
  X[外部事件和定位] --> L[事件与证据关联]
  W --> L
  V --> P[位置投影]
  L --> P
  L --> Y[复核决定]
  P --> S[快照]
  Y --> S
  S --> O[字段受限的研究摘要]
  V --> T[显示缓存]
  W --> T
~~~

快照无定位时记录缺项原因，不合成坐标。显示缓存只用于展示。分析输入只能指向源或正式衍生修订。

## 5　状态机及写入条件

### 项目会话 R01

~~~mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Opening: P02 打开新项目或既有项目
    Opening --> ReadOnly: 无写租约
    Opening --> Recovering: 中断痕迹
    Opening --> Writable: 校验通过且独占写入
    Opening --> Closed: 格式不兼容
    Recovering --> Writable: 一致且获写权限
    Recovering --> ReadOnly: 仅可诊断
    ReadOnly --> Closed: 释放引用
    Writable --> Closing: 关闭请求
    Closing --> Writable: 用户取消关闭
    Closing --> Closed: 草稿和任务处理完毕
~~~

关闭前可选择提交或丢弃临时编辑、取消关闭。运行中的任务先等待或请求取消，若进程已失联则记录中断待恢复。所有新提交必须验证项目身份，切项目时使上一会话的回包失效。

### 事件复核 R07

~~~mermaid
stateDiagram-v2
    [*] --> Pending: 新事件修订
    Pending --> Confirmed: confirm
    Pending --> Rejected: reject
    Pending --> Deferred: defer
    Deferred --> Confirmed: 追加复核
    Deferred --> Rejected: 追加复核
    Confirmed --> Rejected: 更正
    Rejected --> Confirmed: 更正
    Confirmed --> Deferred: 退回待定
    Rejected --> Deferred: 退回待定
    Confirmed --> Pending: 新修订
    Rejected --> Pending: 新修订
    Deferred --> Pending: 新修订
~~~

图表示当前事件指针投影。新修订不重写旧结论。相同目标再次复核要引用上一条决定并追加更正理由，按 P11 比较预期意见。仅更正理由时状态不变，仍追加新意见。事件确认、定位证据可用性和计算成功是独立维度，任何一个都不能替另一个赋值。

### 计算尝试 R09

~~~mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Running: 资源可用
    Queued --> Canceled: 取消生效
    Running --> Validating: 进程返回
    Running --> Failed: 明确错误
    Running --> Interrupted: 失联
    Running --> Canceling: 请求取消
    Validating --> Publishing: 输出有效
    Validating --> Failed: 校验不通过
    Validating --> Interrupted: 校验期间中断
    Validating --> Canceling: 请求取消
    Publishing --> Succeeded: 事务成功
    Publishing --> Canceled: 取消先提交
    Publishing --> Interrupted: 回执未知
    Publishing --> Failed: 确认发布失败
    Canceling --> Canceled: 取消确认
    Canceling --> Interrupted: 回执未知
    Interrupted --> Succeeded: 查到已提交回执
    Interrupted --> Failed: 确认未发布且执行已结束
    Interrupted --> Canceled: 查到取消回执
~~~

成功、失败和已取消为本次尝试终态。中断先对账，不能因缺少通知直接重算。确认失败后重试分配新 attemptId，旧尝试迟到输出不得发布。E3 排队不持有写事务，G3 的人工等待不占用计算进程。
