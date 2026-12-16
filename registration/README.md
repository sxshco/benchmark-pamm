# PAMM 登记材料

本目录提供原包构建、实测证据采集和离线校验工具。平台登记由发布人单独执行。已安装的本地开发版使用 Forge Gateway 1.1.4，登记版锁定公共 Registry 中的 Forge 1 Gateway 1.1.0。

## 版本文件

[0.1.0 登记目录](pamm-0.1.0/) 保存[测评节点参数](pamm-0.1.0/nodes/pamm_benchmark/node.json)、[推理节点参数](pamm-0.1.0/nodes/pamm_openpi_infer/node.json)、[Skill 元数据草稿](pamm-0.1.0/skill/skill.draft.json)、三个原包和 [依赖锁](pamm-0.1.0/locks.json)。录像、实测结果和带证据的 `skill.json` 保存在独立验收目录。当前阶段为发布准备，平台版本以 Registry 的发布记录为准。

在仓库根目录使用 Python 3.11 和 PyYAML 检查随仓库提供的原包。

```bash
python registration/verify.py registration/pamm-0.1.0 --packages-only
```

## 在独立工作目录生成

从 [安装指南](../README.md) 完成部署，保持 Skill 停止，在工作目录执行以下命令。第一条生成两个 Node 的登记参数和原包、Skill 原包和元数据草稿。第二条安装同一批制品并执行真实测评，第三条独立复核文件。

```bash
source environments/activate.sh
python benchmark-pamm/scripts/prepare_registration.py
bash benchmark-pamm/scripts/run_registration.sh
python registration/pamm-0.1.0/verify.py
```

工具使用项目内的 Core 环境和私有 Dora 服务。完整流程需要 Linux、NVIDIA GPU、已配置的模型和仿真环境。材料目录按版本新建，保留既有的原包、回执和录像。

## 文件与顺序

| 顺序 | 登记输入 | 类型 | 平台制品仓库 |
| --- | --- | --- | --- |
| 1 | `nodes/pamm_benchmark/node.json` | other | `other-benchmark-pamm` |
| 2 | `nodes/pamm_openpi_infer/node.json` | operator | `operator-pamm-openpi` |
| 3 | `skill/skill.json` | skill | 平台托管 |

文件路径均相对于 `registration/pamm-0.1.0/`。两个 Node 各自携带 `artifacts/`，压缩包主入口为 `<entrypoint>/<entrypoint>`，权限为 0755。源码仓库固定为 [sxshco/benchmark-pamm](https://github.com/sxshco/benchmark-pamm)，实现位置使用生成两个 Node 的提交 `6a1768b748e612325ad2ef499140fcb449ff8caf` 和根目录 `.`。发布前确认平台具备源码读取权限，并核对拟用制品仓库的组织绑定。

Skill 的 `skill.yaml` 使用 manifest v2，通过 `registry` 锁定 Gateway、测评节点和 OpenPI 推理节点。两项新增 Node 正式发布并逐项核对版本、入口和 SHA 后，再提交 Skill。包外登记参数使用整数 `forge_version=1`。平台表单以 JSON 为字段参考，节点上传原包，Skill 上传原包及其对应的实测视频。脚本登记输入中的文件路径以各自 JSON 所在目录为基准。

## 评测目标

证据任务是在 `pi05` 下对 agent40 Case 00 执行诊断，记录至少一次由仿真环境确认的归位，并通过官方复算。默认预算为 4,000 步。延长版用 `BP_EVIDENCE_STEPS=6000 bash benchmark-pamm/scripts/run_registration.sh` 执行 6,000 步，脚本逐轮校验启动参数、实测步数和推理次数。原始录像来自此包本轮生成的 `rollout.mp4`，按文件字节直接复制。采集器检查 Skill 安装内容、归档哈希、Gateway 回执、原始轨迹、环境事件、逐帧解码和评分一致性，然后写入 `skill/skill.json`。

`review/evidence.json` 将视频摘要与当前 Skill 原包 SHA 关联，分别记录 `benchmark_status` 和 `robot_success`。前者是测评执行结果，后者是四物体整场任务的完成结果。审核时应按实测范围认定成功。平台接收原包后才生成 revision 和 file_id。

`scripts/prepare_registration.py` 固定了所引用的节点源码提交与平台依赖。后续版本须按新实现更新版本、源码定位和锁，重新验证并录制。
