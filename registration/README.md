# PAMM 登记材料

本目录提供原包构建、实测证据采集和离线校验工具。平台登记由发布人执行。已安装的本地开发版使用 Forge Gateway 1.1.4，登记版锁定公共 Registry 中的 Forge 1 Gateway 1.1.0。

## 版本文件

[0.2.0 登记目录](pamm-0.2.0/) 保存[测评节点参数](pamm-0.2.0/nodes/pamm_benchmark/node.json)、[推理节点参数](pamm-0.2.0/nodes/openpi_infer/node.json)、[Skill 元数据草稿](pamm-0.2.0/skill/skill.draft.json)、三个原包和 [依赖锁](pamm-0.2.0/locks.json)。录像、实测结果和带证据的 `skill.json` 保存在独立验收目录。本次 Skill 使用独立的 `openpi_infer`。历史版本保存在 [0.1.0 登记目录](pamm-0.1.0/)。

在仓库根目录使用 Python 3.11 和 PyYAML 检查随仓库提供的原包。

```bash
python registration/verify.py registration/pamm-0.2.0 --packages-only
```

## 在独立工作目录生成

按照[安装指南](../README.md)准备 Linux、NVIDIA GPU、模型和仿真环境。保持 Skill 停止，在仓库上一级工作目录生成两个 Node 的参数和原包、Skill 原包和元数据草稿。每次采集使用独立工作目录，保留既有的原包、回执和录像。

```bash
source environments/activate.sh
python benchmark-pamm/scripts/prepare_registration.py
```

### 采集测评功能的成功运行证据

本任务通过 PhyAgentOS 核对两个任务目录，在 `pi05` 下运行 agent40 Case 00，导出 200 步双视角仿真与轨迹，并核对官方复算。录屏工具实时采集独立 Qt 窗口，显示 Gateway 事件、本轮相机回放和实际评分。PyQt5 仅用于可选录屏工具，单独安装在项目验收目录。

```bash
set -eo pipefail
r="$BP_ROOT/acceptance/recorder"
gw=registry-deps/gateway-1.1.0-linux-x86_64.tar.gz
mkdir -p registry-deps "$r"
mkdir -m 700 -p "$r/xdg"
curl -fL --retry 3 -o "$gw" \
  https://github.com/PhyAgentOS/adapter-forge-gateway/releases/download/v1.1.0/forge-gateway-v1.1.0-ubuntu20.04-x86_64.tar.gz
echo "bb42c141b299a854fed2ff31f20be5b83551c7c47a30bce06fccd717da202387  $gw" | sha256sum -c -
uv pip install --python environments/paos/bin/python --target "$r/qt" \
  PyQt5==5.15.11 PyQt5-Qt5==5.15.19 PyQt5-sip==12.20.1
QT_QPA_PLATFORM=offscreen XDG_RUNTIME_DIR="$r/xdg" PYTHONPATH="$r/qt" \
  python benchmark-pamm/registration/record_workflow.py "$r/workflow"
python benchmark-pamm/scripts/collect_workflow.py "$r/workflow"
python registration/pamm-0.2.0/verify.py
```

成功条件包括目录与上游逐项一致、Gateway 返回 `succeeded`、轨迹和相机帧完整、指标和逐步评分与官方复算逐字节一致。结果见 `review/workflow/audit.json`。录屏中的 `Robot success` 单独报告四物体任务结果。这份录屏的任务目标是通过 PhyAgentOS 运行测评、导出结果并完成独立复算。

## 文件与顺序

| 顺序 | 登记输入 | 类型 | 平台制品仓库 |
| --- | --- | --- | --- |
| 1 | `nodes/pamm_benchmark/node.json` | other | `other-benchmark-pamm` |
| 2 | `nodes/openpi_infer/node.json` | operator | `operator-openpi-runner` |
| 3 | `skill/skill.json` | skill | 平台托管 |

文件路径均相对于 `registration/pamm-0.2.0/`。两个 Node 各自携带 `artifacts/`，压缩包主入口为 `<entrypoint>/<entrypoint>`，权限为 0755。两个节点均为 `0.1.0`，根目录为 `.`。测评节点沿用 [benchmark-pamm 6a1768b](https://github.com/sxshco/benchmark-pamm/tree/6a1768b748e612325ad2ef499140fcb449ff8caf) 的制品。推理节点来自 [operator-openpi-runner 5116e12](https://github.com/sxshco/operator-openpi-runner/tree/5116e12f3d3e2e64f199acf1e6d01ba378098646)。发布前确认平台具备源码读取权限，并核对拟用制品仓库的组织绑定。

Skill 的 `skill.yaml` 使用 manifest v2，通过 `registry` 锁定 Gateway、测评节点和 OpenPI 推理节点。两项新增 Node 正式发布并逐项核对版本、入口和 SHA 后，再提交 Skill。包外登记参数使用整数 `forge_version=1`。平台表单以 JSON 为字段参考，节点上传原包，Skill 上传原包及其对应的实测视频。脚本登记输入中的文件路径以各自 JSON 所在目录为基准。

## 另行采集物体归位证据

在新工作目录中完成上述原包准备后，执行 `bash benchmark-pamm/scripts/run_registration.sh`。

证据任务是在 `pi05` 下对 agent40 Case 00 执行诊断，记录至少一次由仿真环境确认的归位，并通过官方复算。默认预算为 4,000 步。延长版用 `BP_EVIDENCE_STEPS=6000 bash benchmark-pamm/scripts/run_registration.sh` 执行 6,000 步，脚本逐轮校验启动参数、实测步数和推理次数。原始录像来自此包本轮生成的 `rollout.mp4`，按文件字节直接复制。采集器检查 Skill 安装内容、归档哈希、Gateway 回执、原始轨迹、环境事件、逐帧解码和评分一致性，然后写入 `skill/skill.json`。

物体归位录像的 `review/evidence.json` 将视频摘要与当前 Skill 原包 SHA 关联，分别记录 `benchmark_status` 和 `robot_success`。前者是测评执行结果，后者是四物体整场任务的完成结果。审核时应按实测范围认定成功。平台接收原包后才生成 revision 和 file_id。

`scripts/prepare_registration.py` 固定了所引用的节点源码提交与平台依赖。后续版本须按新实现更新版本、源码定位和锁，重新验证并录制。
