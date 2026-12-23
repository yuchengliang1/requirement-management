# 06　接口架构｜输入、输出和失败语义

[目录](README.md) · 上一步 [05 数据](05-data.md) · 下一步 [07 动态行为](07-behavior.md)

0.11.0 研究预览扩展了已选定位的 origin 值。外部点维持 external，本地事件级头皮 EEG 估计使用 local-ecd。模型、拟合向量和文件摘要保留在项目内。见[脑源估计输入说明](../iteration-04.md)。

本文定义进程无关的调用约定。API 编号是追踪键，不预设网络、语言或序列化库。桌面端只通过 A4 进入 G1 的业务用例，C 仅获取授权的只读端口和已验证上下文。内部端口不能直接作为用户入口。G、E 在启动时接收注入的实现。

## 统一约定

- 所有项目内调用带 Context = {projectId, sessionToken, actorId, requestId, contractVersion}。创建/打开前仅用本地操作者、请求 ID、契约版本和起始位置。会话令牌由打开动作产生。后台使用固定项目能力及尝试 ID，不依赖界面是否仍打开。不得把会话令牌写进报告或日志。
- Q 为只读，W 为变更，J 为后台任务，N 为订阅。Q 可取消，异步显示回包附带调用时的 Context 标识及 selectionKey。W 额外带 commandId、expectedHeads（对象 ID 到预期修订，新对象预期为空），由 G1 或 E6 经 P15 提交。本表中 P01 的创建以目标不存在为前置，P02 的打开关闭只改变会话。
- 同步部分只校验小型描述或缓存状态。解析、大块 I/O、发布和导出均异步，返回请求句柄，最终一次交付 Result。J 入队返回 TaskRef，终态另查。Result 为 Ok(value,warnings) 或 Err(code,scope,retryable,details)，不以空数组伪装失败。details 提供冲突对象或缺项，不含患者身份、绝对路径或原始信号。
- 默认版本 v1。未知可选字段可忽略，单位、坐标轴或必填字段含义变化必须升主版本。读取端不支持时返回 UNSUPPORTED，不得写回降级内容。每个示例值均为合成标识。

## 接口清单

| ID | 名称 / 模式 | 入口或约定提供方 | 输入（省略统一字段） | 成功输出 | 主要失败 |
|---|---|---|---|---|---|
| P01 | CreateProject W | G1 B1 D5 | subjectId, examIds[], target, commandId | ProjectRef, initialSeq | CONFLICT, IDENTITY |
| P02 | OpenOrClose Q/会话 | G1 D5 | open(locator,mode) 或 close(sessionToken,pendingPolicy) | SessionInfo 或 Closed | BUSY, INCOMPLETE, UNSUPPORTED |
| P03 | InspectImport Q | G1 D7 F3 | projectId, sources[], declaredExam, kind | ticket?, digest, normalizedDescriptors, issues[], canCommit | FORMAT, DIRECTION, UNIT, IDENTITY, REF |
| P04 | ConfirmImport W | G1 B1 | ticket, digest, examId, confirmedBindings | Receipt, revisionIds[] | STALE, IDENTITY, REF, INCOMPLETE |
| P05 | Describe Q | D1 D8 | rev, purpose | kind, axes, units, extent, availability, capabilities | REF, FORBIDDEN |
| P06 | ReadPlane Q | D7 | volumeRev, plane, chainRefs[], grid, interpolation, requestKey | pixelsRef, pixelToFrame, orientation, requestKey | GEOMETRY, OUTSIDE, STALE |
| P07 | ReadWindow Q | D7 D3 | recordingRev, segmentId, channelIds[], start, end, purpose, maxColumns? | blockRef, sampleRange, unitByChannel, representation | GAP, OUTSIDE, UNIT |
| P08 | MapPoint Q | D2 | xyz, sourceFrame, unit, targetFrame, directedChain[] | continuousPosition, unit, usedChain | GEOMETRY, OUTSIDE, UNIT |
| P09 | SaveEvent W | G1 B4 | recordingRev, segmentId, start, end?, channelIds, label, priorRev? | Receipt, eventRev, affectedRefs | GAP, OUTSIDE, REF, CONFLICT |
| P10 | SelectEvent Q | G1 B6 | selectionKey, eventRev, referenceVolumeRev?, chosenLinkRev?, directedChain? | Selection，见下方 | REF, FORBIDDEN, STALE |
| P11 | SubmitReview W | G1 B4 | targetRev, previousReviewId?, decision, reasonCode, reason | Receipt, reviewId | CONFLICT, REF, FORBIDDEN |
| P12 | FreezeSnapshot W | G1 B8 | eventRev, reviewIds[], chosenLinkRevs[], omittedCode?, omittedReason?, display, directedChain[] | Receipt, snapshotId, frozenSeq | REF, STALE, INCOMPLETE |
| P13 | ExportSnapshot J | G1 B8 | snapshotId, destinationRef, profile, commandId | TaskRef → exportRef, digest, historical | INCOMPLETE, IO, FORBIDDEN |
| P14 | TaskControl J/Q | E3 | submit(spec,submissionKey) / get(taskId) / cancel(taskId,attemptId,commandId) | TaskRef 或 State, attemptId, outputRefs | CONFLICT, BUSY, INTERRUPTED |
| P15 | Commit W | D5 F1 | commandId, payloadDigest, expectedHeads, changes, audit, attemptGuard? | Receipt(commitSeq,changedRefs,commandId) | CONFLICT, IO, FORBIDDEN |
| P16 | ObserveChanges N | D6 | projectId, afterSeq, kinds | Notification 或 RESYNC，返回 unsubscribe | STALE, FORBIDDEN |

P01 只创建项目。P02 统一负责打开新项目或既有项目并签发会话。P03 可以成功返回隔离描述（canCommit=false，issues 给出原因）。无法可信解析时返回 Err，不签发可确认的 ticket。P04 重新核对项目、来源摘要、会话和绑定，不接受换文件后复用旧确认。未解除阻断项的批次整批不写入，用户可剔除问题资产后重新预检。

## 场景契约

### 影像

Plane 为 frameId、origin[3]、两个单位正交方向和物理像素间距。grid 为正整数宽高。像素 (u,v) 对应 origin + u×du×axisU + v×dv×axisV。输出附方向标记依据及有效区域，超出图像区域用无效掩膜，不以黑色推断实际数值。标签图禁止连续值插值。P08 的链每项带变换修订与正反方向。相同空间同单位可显式返回空链。若目标是体素网格则检查范围。

### 信号

P07 的 purpose=analysis 返回原始样点和精确通道次序，不允许 maxColumns。purpose=display 可返回每桶极值和对应样点范围，精确测量须重新取样点。P06/P07 的大载荷用只读句柄，消费者在渲染完成、取消或丢弃迟到数据时均须释放。读失败保留时间轴并标明缺口。

### 外部事件与定位

M1 外部输入采用 UTF-8 JSON 对象，schemaVersion=1，projectId、subjectId、examId 显式绑定。events、eventSets、results、links 均为数组，provenance 是来源字典。字段与 [数据字典](05-data.md) 对齐。[示例](examples/m1.json) 另带 volume 和 recording 作为解析后的前置数据替身，description、orientationProbe、expect 只用于测试，不参与导入。正式导入的引用必须映射到当前项目内已有或同批新建的唯一修订。引用不明、重复 ID、缺 frameId、非有限数一律拒绝。有已知源空间但尚无空间链，允许查看出处并禁用叠加。

### 联动查询

selectionKey = 项目会话、联动组、递增选择号、目标影像修订和变换链签名。查询返回原始事件区间、directLinks、groupLinks、state、point?、reason?。以下规则依次适用。

1. 无直接关联为 none，组级结果进入 groupLinks，绝不升级为直接证据。
2. 多条直接关联且未点选为 choose。无效 chosenLinkRev 返回 REF。
3. 单条或已明确选择，空间或版本不满足为 blocked，reason 给出缺项。未加载影像仍可查看波形。
4. 全部通过为 mapped，返回坐标、单位、实际链和来源。只有 mapped 能显示定位标记。

使用合成样例的 P10 交互摘录（省略公共字段）。

~~~json
{
  "request": {"eventRev":"E01@1","referenceVolumeRev":"V@1","selectionKey":"session1/left/41/V@1/T@1-inverse"},
  "response": {
    "selectionKey":"session1/left/41/V@1/T@1-inverse",
    "state":"mapped","directLinks":["L01@1"],"groupLinks":["L04@1"],
    "range":[12500,12600],"point":{"xyz":[25,20,15],"frameId":"IJK-A","unit":"voxel"},
    "origin":"external","usedChain":[{"rev":"T@1","direction":"inverse"}]
  }
}
~~~

### 复核与导出

P11 仅记录指定修订的意见。首次提交要求当前意见为空，更正要求 previousReviewId 等于该目标的最新意见。P15 在提交时原子核对该条件。P12 再核对最新意见、事件及证据的版本和范围，M1 每次最多采纳一个可映射的直接关联。没有采纳定位时必须填写 omittedCode 和本地说明。待定允许保存草稿快照，P13 只接受确认或驳回的终态快照。

P13 先校验授权和引用完整性，仅写入明确选择的全新目标，以临时文件完成后发布。导出开始时在同一已提交版本下比对输入头指针和最新复核意见，任一变化即标 historical。内容始终取自冻结版本。重试同一命令读取原回执，另存为新目标使用新命令号。

研究摘要字段白名单为 schemaVersion、projectCode、snapshotId、historical、eventRev、segmentId、sampleRange、rateHz、decision、reasonCode、resultRev、origin、sourceFrame、unit、xyz、chainRevs、omittedCode。xyz 与 unit 描述结果的原始空间，chainRevs 保留每一步的修订和方向。无定位时结果字段明确为空。reasonCode 取预定义码，未采纳的原因码包括 NO_LINK、UNMAPPED、NOT_SELECTED。导出引用使用项目内生成的代号，外部标识不得原样透传。自由文本、身份、路径及原始数据均留在本地。

### 提交与事件

P15 先校验权限，再按项目和 commandId 去重。相同摘要返回原回执，摘要不同报 CONFLICT。新请求才检查 expectedHeads、当前尝试和取消状态。P16 仅发送 projectId、commitSeq、changedRefs、kind，订阅方丢弃旧序号，断档重查，不能用通知重放一次写入。

## 错误策略

| 错误码 | 用户后续操作 | 自动重试 |
|---|---|---|
| FORMAT、UNSUPPORTED、DIRECTION、UNIT、IDENTITY | 显示字段与原因，补齐来源、重选文件或明确确认允许处理的项 | 禁止猜测值 |
| REF、GEOMETRY、GAP、OUTSIDE | 标出对象、区间或缺链，关闭相应显示。GEOMETRY 细分缺失、冲突、不可逆 | 修正输入后重查 |
| STALE、CONFLICT | 丢弃旧读结果或显示写差异，重读当前修订 | 不盲目重放写入 |
| BUSY、FORBIDDEN | 等候、只读或申请授权，不尝试绕过 | 仅资源就绪可重新排队 |
| IO、INCOMPLETE、INTERRUPTED | 查回执及完整性，恢复缺项，允许显式重试 | 仅已知幂等且确认未提交的操作 |
| RESYNC | 从当前持久化状态重新订阅 | 不创建新修订 |
