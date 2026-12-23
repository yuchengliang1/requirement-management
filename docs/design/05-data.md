# 05　数据架构｜一条复核结论如何追到原始数据

[目录](README.md) · 上一步 [04 依赖](04-dependencies.md) · 下一步 [06 接口](06-interfaces.md) · [合成输入和期望](examples/m1.json)

## 1　数据分区与主键

按受试者组织检查，按项目组织使用权，按对象修订组织计算，按快照组织复核证据。M1 项目自包含，导入后保留原始资产的只读副本。项目内同一资产可以被多次分析引用。跨项目保留原始来源和摘要，可独立复制。首版不依赖共享资产服务，也不按同名、同路径或相同摘要自动合并身份。

~~~mermaid
erDiagram
    SUBJECT ||--o{ EXAM : has
    SUBJECT ||--o{ PROJECT : owns
    PROJECT ||--o{ PROJECT_EXAM : binds
    EXAM ||--o{ PROJECT_EXAM : included
    EXAM ||--o{ ASSET : contains
    PROJECT ||--o{ DATA_OBJECT : indexes
    DATA_OBJECT ||--|{ REVISION : versions
    REVISION ||--o{ INPUT_EDGE : downstream
    REVISION ||--o{ INPUT_EDGE : upstream
    ASSET }o--o{ REVISION : sources
    REVISION ||--o{ REVIEW : target
    PROJECT ||--o{ SNAPSHOT : freezes
    SNAPSHOT }o--|{ REVIEW : records
    SNAPSHOT }o--|{ REVISION : references
~~~

两条 INPUT_EDGE 关系是同一张边表的两个外键。引用必须在项目范围内解析。对象用稳定 objectId，具体内容用 rev。下文 E01@1 仅为可读样例，实际值视作不透明 ID，不能解析字符串推断版本先后。项目只维护每个对象的当前指针。修改用新修订和 parentRev，禁止覆盖原内容。时间戳统一保存 UTC，排序和冲突检测按 commitSeq 和预期修订，不能依赖机器时钟顺序。

## 2　最小数据字典与写入权

id 为非空标识，ref 为不可变修订引用，[] 为有序列表，? 为可空。未注明可空的字段必须提供。空数组和未知值分别处理。每条变更都带项目、操作者、命令 ID、提交序号和时间。以下为逻辑记录，可映射为多张表。B 决定业务是否合法，D5 经 F1 统一提交。

| 对象 | 负责 | 关键字段与类型 | 关系与约束 |
|---|---|---|---|
| Subject / Exam | B1 | subjectId:id, examId:id, sourceKey:text, acquiredAt?:UTC | 一个检查只归一人，未知身份先隔离 |
| Project / ProjectExam | B1 D5 | projectId:id, projectCode:id, subjectId:id, formatVersion:int, examIds:id[], commitSeq:int | 项目代号独立生成，不嵌入身份信息。一个项目一个受试者，检查归属须一致。会话另有 sessionToken |
| Asset | B1 F2 | assetId:id, examId:id, format:text, parts:[locator,sizeBytes,digest], parserVersion:text | 原始文件集合只读，正式引用用资产 ID。locator 限项目内部 |
| DataObject / Revision | D1 D4 | objectId:id, kind:text, rev:id, parentRev?:ref, schemaVersion:int, assetIds:id[], bodyRef:id | 同一对象的 parentRev，历史修订不可原地编辑 |
| InputEdge | D4 | fromRev:ref, toRev:ref, kind:enum, role:text | 上游→下游，计算边无环，证据关联与血缘分开 |
| Volume | B2 | rev, shape:int[3], voxelFrame:id, frameId:id, affineRev:ref, orientationStatus:enum | 轴顺序显式声明，方向冲突阻止空间使用 |
| Frame / Transform | D2 | frameId:id, axes:text[], unit:text / rev, from:id, to:id, kind:enum, mapping:matrix或ref, reviewRef?:id | frameId 标识固定定义。链是有顺序及方向的修订列表 |
| Recording / Segment | B3 D3 | rev, channels:[id,unit], segments:[id,rateHz,startSec,count,gaps] | 样点按段从零计，rateHz 为正有理数，缺口以区间表示 |
| Event | B4 | rev, recordingRev:ref, segmentId:id, start:int, end?:int, channelIds:id[], label:text, origin:text | 点无 end。区间不得越界或跨缺口，通道必须存在 |
| EventSet | B4 | rev, members:ref[] | 非空、去重，成员引用精确事件修订 |
| Result | B6 | rev, origin:external或computed, method:text, provenanceRef:id, frameId:id, unit:text, payload:typed | M1 点为有限 xyz[3]。外部结果的缺失参数显式记 unknown |
| EvidenceLink | B6 | rev, scope:event或set, targetRev:ref, resultRev:ref | 一个结果可有多条明确关系。按 scope 检查目标类型，禁止按时间猜测 |
| Review | B4 等目标所有者 | reviewId:id, targetRev:ref, decision:confirm/reject/defer, reasonCode:enum, reason:text, actorId:id, supersedes?:id | 意见只能追加，替代对象须同一目标。待定不算已确认 |
| Snapshot | B8 | snapshotId:id, projectCode:id, eventRev:ref, reviewIds:id[], chosenLinkRevs:ref[], omittedCode?:enum, omittedReason?:text, inputRevs:ref[], chain:[rev,direction][], display:record, frozenSeq:int | 冻结时展开证据引用和输入闭包。无采纳定位须记录原因。保留当时范围与样式 |
| Task / Attempt | E3 E6 | taskId:id, projectId:id, specRef:id, attemptId:id, state:enum, outputs:ref[] | 一次发布对应一个有效尝试。不能从当前 UI 读取患者 |
| Receipt / Audit | D5 F1 F6 | commandId:id, payloadDigest:text, actorId:id, changeRefs:ref[], commitSeq:int, recordedAt:UTC | 同一项目同一命令 ID 只产生一个已提交回执 |

### 事件与结果的类型关系

~~~mermaid
classDiagram
    class EventRevision {
        recordingRev
        segmentId
        start
        end
    }
    class EventSetRevision {
        members
    }
    class EvidenceLink {
        scope
        targetRev
        resultRev
    }
    class ResultRevision {
        origin
        frameId
        payload
    }
    class Review {
        targetRev
        decision
    }
    class Snapshot {
        frozenSeq
        inputRevs
    }
    EventSetRevision o-- EventRevision : references
    EvidenceLink --> EventRevision : event scope
    EvidenceLink --> EventSetRevision : set scope
    EvidenceLink --> ResultRevision
    Review --> EventRevision
    Snapshot --> Review
    Snapshot --> EvidenceLink
~~~

每条关联只能取一种目标。E01@1 属于 SET@1 时，SET@1 的 P04@1 仍是组结果。E03@1 的两条直接关联必须显式选择。修改事件得到 E01@2，既不搬运 E01@1 的确认，也不让旧组悄悄换成员。无关联与计算失败是两种状态。

### 扩展数据边界

| 阶段 | 对象及所有者 | 最少引用与不变量 |
|---|---|---|
| 影像建模 | Segmentation、Surface / B2 | referenceVolumeRev、labelSchema、frameId、meshRev。平滑显示不能覆盖分割掩膜 |
| 电极分析 | Electrode、Contact、ChannelBinding / B5 | electrodeRev、contactIds、recordingRev、channelId、role。导联可引用多个触点 |
| 本地源定位 | HeadModel、ForwardModel、SourceEstimate / B6 | 固定导电模型、传感器顺序、配准链和输入信号。动态结果带时间轴、顶点映射和网格修订 |
| 规划研究 | Plan、Target、Trajectory、Instrument / B7 | 引用快照及各自几何修订，规划版本独立，不反写证据 |
| 自动化 | WorkflowDefinition、Run、Batch / G | 模板版本、项目、输入修订、节点尝试和 taskId，详见 [03](../03-工作台与应用协调.md) |
| 采集及协作 | StreamSegment / H、Assignment / I | 已提交边界、时钟锚点、断点。待办绑定目标修订，不能替代 Review |

## 3　空间与时间契约

~~~mermaid
flowchart LR
  VOX[体素索引 ijk] -->|影像仿射| RAS[个体 MRI RAS 毫米]
  DEV[设备] -->|设备到头部| HEAD[头空间]
  HEAD -->|确认的配准| RAS
  CT[CT 物理空间] -->|CT 配准| RAS
  RAS -->|有效逆映射| VIEW[连续体素坐标]
~~~

- 空间用列向量，v目标 = T目标←源 × v源，先 A 后 B 时总变换为 B × A。单位转换只能在显式边执行一次。同名空间、不同检查或不同绑定不得默认等同。仿射矩阵最后一行为 [0,0,0,1]，逆向使用先核实可逆及条件。非线性变换若无经确认的逆映射，返回不可用。
- M1 的三个索引从 0 开始，整数指体素中心。保留连续坐标。显示取最近中心，恰好一半向较大索引取，采样范围每轴为 [-0.5,n-0.5)。越界不吸附。屏幕轴有向量与标签，不能根据屏幕左右猜解剖方向。
- 合成体模 (2i−40, 2j−60, 3k−30) 把 (25,20,15) 映到 (10,−20,15) mm。第二例交换轴并翻转，用不同的已知点检测错侧。两个方向都用同一个错误矩阵做往返并不能检出错侧。
- 时间在记录段内取整型样点，t = startSec + sample/rateHz。区间 [s,e) 满足 0 ≤ s < e ≤ count，点满足 0 ≤ s < count。跨记录要有时钟锚点，跨重采样要有回映射。摘要不能用于精确标记。1000 Hz 的 [12500,12600) 恰好 100 个样点，结束时刻不含在内。

## 4　生命周期与保存

| 变更 | 受影响的当前对象 | 保留 |
|---|---|---|
| 调窗或场景移除 | 重绘，释放视图引用 | 原始体素、正式修订和快照 |
| E01 调整边界 | 新修订待审，引用旧事件的当前集合待核对，相关计算需重算 | 旧组成员、旧复核和无关信号 |
| CT 配准被替代 | 依赖旧链的叠加重新映射、计算过期、证据提示复核 | 未经该链的外部点及历史快照 |
| 已登记文件缺失 | 依赖项不可用，阻止完整导出 | 记录缺项，禁止用同名文件替换 |

建议的项目交换边界为版本清单、可一致恢复的元数据、原始及衍生文件、快照和审计。清单记录项目 ID、格式版本、提交序号、资产引用、大小及摘要算法和摘要值。用项目内相对标识解析，不保存机器绝对路径。缓存、临时输出和打开中的句柄不进备份。升级和恢复见 [08](08-runtime.md)。

查询历史依照快照，日常查询依照当前指针，两者分离。移除项目引用前检查所有引用及快照，有引用时只允许从视图隐藏。首版不做跨项目级联物理删除。
