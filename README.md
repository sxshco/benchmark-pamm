# PAMM × PhyAgentOS

本工程将 [PAMM](https://github.com/HCPLab-SYSU/PAMM) 的 Franka 仿真测评和 [π0.5 微调模型](https://huggingface.co/pamm-project/pamm-franka-simulation-pi0.5) 封装成 PhyAgentOS 的本地 Skill `pamm`。Skill `0.2.0` 通过 [operator-openpi-runner](https://github.com/sxshco/operator-openpi-runner) 的 `openpi_infer` 节点运行五组策略。PAMM 仓库负责仿真、任务目录、观测和动作映射、评分与归档。

## 安装

运行环境为 Linux x86_64、Python 3.11、NVIDIA GPU、CUDA 和 EGL。命令行工具包括 Git、Bash、curl、iproute2、util-linux 和 FFmpeg。选择至少有 18,000 MiB 空闲显存的设备。五组模型参数占用约 62.2 GB。

1. 根据 [PAMM 仿真环境指南](https://github.com/HCPLab-SYSU/PAMM/blob/9cbb3d9397019959fc388157b3b5053e69cc16f5/collection/deploy/README.md) 准备 RoboCasa、robosuite、Panda 标定和厨房资产。将依赖源码放在 `$BP_SIM_ROOT/deps/` 下，仿真 Python 环境中安装 pytest。
2. 根据 [PAMM OpenPI 指南](https://github.com/HCPLab-SYSU/PAMM/blob/9cbb3d9397019959fc388157b3b5053e69cc16f5/training/README.md) 准备 JAX 策略依赖。设置 `BP_POLICY_ENV` 指向该虚拟环境。
3. 在独立工作目录中克隆本仓库。以下命令使用 GitHub CLI 和 Hugging Face CLI。将仿真与策略环境变量改成实际绝对路径。

```bash
mkdir -p "$HOME/pamm-workspace"
cd "$HOME/pamm-workspace"
gh repo clone sxshco/benchmark-pamm benchmark-pamm

export BP_ROOT="$PWD"
export BP_SIM_ROOT=/path/to/simulator
export BP_SIM_ENV=/path/to/simulator/.venv
export BP_POLICY_ENV=/path/to/openpi/.venv
export BP_MODEL_ROOT="$PWD/checkpoints"
hf download pamm-project/pamm-franka-simulation-pi0.5 \
  --revision 4d88ea0e3788a59189350130781f6d24d7cb17a8 \
  --local-dir "$BP_MODEL_ROOT"
bash benchmark-pamm/scripts/bootstrap.sh
```

`BP_MODEL_ROOT` 直接包含 `MIX/`、`F/`、`C/`、`G/` 和 `S/`。安装脚本会校验 87 个文件，使用共享参数目录并复制各组归一化统计。设置 `BP_TOKENIZER` 可指定本地 PaliGemma tokenizer。默认从 big_vision 下载并校验。安装预检使用 GPU 0，`BP_GPU` 可指定设备。

所有命令均在 `benchmark-pamm/` 的上级工作目录运行。安装脚本按 [OpenPI 节点锁](locks/openpi.json) 将独立仓库检出到同级的 `operator-openpi-runner/`，校验构建包 SHA-256，安装 PAMM 固定版本、PhyAgentOS Core 1.2.0、Dora 0.4.1 和 Forge Gateway 1.1.4，在项目内完成本地 Skill 与节点安装。

## 运行一次测评

```bash
bash benchmark-pamm/scripts/evaluate.sh pi05 --task-ids 0 --max-steps 20 --video
```

脚本启动指定模型、打印进度和结果路径，退出时停止 Skill 并释放 GPU。将最后一行改成下面的命令即可使用 Case 00 的 14,000 步正式预算。

```bash
bash benchmark-pamm/scripts/evaluate.sh pi05 --suite agent40 --task-ids 0 --video
```

| Profile | 检查点 | 默认筛选 | agent40 示例 |
| --- | --- | --- | --- |
| `pi05` | MIX | 全目标 | `--task-ids 0 1` |
| `pi05_f` | F | Functional | `--task-ids 0 4` |
| `pi05_c` | C | Categorical | `--task-ids 1` |
| `pi05_g` | G | Greedy | `--task-ids 2` |
| `pi05_s` | S | Safety | `--task-ids 3` |

目标由目录中的请求指定。`--target all` 允许专用检查点跨目标评测。`--all` 运行当前筛选下的全部请求。每次运行都会导出完整轨迹，批量评测建议先按单例用量核算磁盘，再按任务 ID 分批启动。

## 持续服务与 Forge 调用

```bash
source environments/activate.sh
bash benchmark-pamm/scripts/dora-service.sh start
paos skill start pamm --profile pi05
paos skill status pamm
python benchmark-pamm/scripts/run.py --task-ids 0 1 --max-steps 20 --video --verify-catalogs
paos skill stop pamm
bash benchmark-pamm/scripts/dora-service.sh stop
```

激活脚本将当前 shell 的 HOME 和缓存定位到项目目录，建议在独立 shell 内使用。Gateway 地址为 `http://127.0.0.1:19146`。私有 Dora 使用 16012、16013 和 16014。节点启动时在空闲显存至少 18,000 MiB 的设备中选择 GPU，策略和 EGL 设备号记录在 `runtime/devices.env`。

| Forge 工具 | 操作 | 输入与结果 |
| --- | --- | --- |
| `pamm.policy` | `policy.runner/serve` | 用 `{}` 建立会话，等待 running，整批复用常驻模型 |
| `pamm.benchmark.describe` | `benchmark.controller/describe` | 查询 `suite`，返回任务编号、请求名、目标、初态、原始预算与目录哈希 |
| `pamm.benchmark.run` | `benchmark.controller/run` | 传入 `suite`、`task_ids` 等参数。轮询状态，读取终态和 `result_file`，最后停止策略会话 |

`benchmark-pamm/scripts/run.py` 通过 PhyAgentOS 的 ForgeToolClient 完成上述调用。原始回执保存在 `acceptance/gateway/<调用目录>/`，实时批次进度写入 `runtime/progress.json`。服务每 200 步和每个回合边界更新一次进度。停止请求在当前回合结束时生效。续跑使用原参数加 `--resume-id <run_id>`，目录锁、任务计划、模型、目录摘要和已完成回合的凭据共同约束复用。残缺回合移入该批次的 `.incomplete/` 后重新执行。

## 测评口径

* `agent40` 的任务 ID 为 0 至 39，前 20 个属于 original_test，后 20 个属于 mix_seen_selected。两组按官方汇总分列。`seen161` 包含 161 个布局和 644 条请求。每条请求都使用目录中的冻结初态 0，重置时校验房间和物理初态。
* 默认 seed 为 42。相同初态与相同轮次使用同一策略噪声种子，`--num-runs` 逐轮递增基础种子。每批上限为 644 回合。默认采用 4、5、6 物体对应的 14,000、17,000、20,000 步预算。`--max-steps` 将运行标为诊断。
* 正式结果位于 `runs/evaluation/<suite>/<variant>/<run_id>/`，诊断位于 `runs/smoke/`。批次输出包括 `run.json`、`summary.json` 和 `metrics.csv`。每条请求目录含报告、评分文件、轨迹、回放模型及按需生成的 `rollout.mp4`。
* `status` 表示测评流程状态。机器人任务结果见 `success`、`success_rate`。PAMM 评分使用官方 `evaluate_export`，包括 ISR、CSR、碰撞、PS、PC 与 F/C/G/S。PS 是最终加权效用，PC 在任务成功时按执行步数归一，失败时按原定预算归一。`--spl` 和 `--ne` 分别开启可选的路径效率与导航终点误差。
* 复算命令为 `bash benchmark-pamm/scripts/rescore.sh <含有trajectory的回合目录> <独立输出目录>`。它调用官方 pamm-score 对应的 Python 模块，逐字节比对指标与逐步记录。评分依据按字段校验，单独记录规划耗时及缓存命中状态。

## 组件和接口

[HumanoidDojo](https://github.com/PhyAgentOS/other-benchmark-humanoiddojo) 的 BenchmarkAdapter 和 [LIBERO](https://github.com/PhyAgentOS/benchmark-libero) 的 benchmark.controller 提供测评端点约定。[LeRobot runner](https://github.com/PhyAgentOS/operator-lerobot-runner) 提供常驻策略会话与场景控制约定。[策略配置生成器](scripts/openpi_profiles.py) 将模型身份、相机、通道、动作长度和归一化摘要写入每个 profile 的 `openpi.json`。[宿主启动脚本](scripts/openpi-python) 选择策略环境和 GPU，为 MIX 指定原始 `mixed_bc:config` 工厂。Runner 通过 OpenPI 原生接口加载 JAX 参数与输入输出变换。

Dora 数据流串联 Gateway、`pamm_benchmark` 与 `openpi_infer`。每个控制步发送两张 224×224 RGB 图像和 20 维状态，场景指令从重置后的环境读取。策略每次输出 10×12 动作块，按帧依次发送 12 维动作。回合标识和帧号配对，重置时清空剩余动作。仿真采用 20 Hz 原生控制、gripper 与 mode 的零阈值、动作边界裁剪及 `annotate_v2`。

## 验证与维护

| 命令 | 用途 |
| --- | --- |
| `bash benchmark-pamm/scripts/test.sh` | 运行接入测试与 PAMM 官方测试 |
| `bash benchmark-pamm/scripts/verify_host.sh --verify` | 检查源码、权重、依赖和构建包 |
| `bash benchmark-pamm/scripts/accept_profiles.sh` | 在 Dora 已启动、Skill 已停止时依次测试五种配置，F 组覆盖回合边界停止和续跑 |
| `python benchmark-pamm/scripts/audit_profiles.py` | 在登记版工作区激活环境，核对已安装 Skill、五组实测、离线动作与续跑回执，生成 `acceptance/verified-profiles.json` |
| `bash benchmark-pamm/scripts/install.sh` | 从当前源码重建并安装，切换工作目录后重新执行 |
| `bash benchmark-pamm/scripts/package.sh` | 打包接入源码、依赖锁、Skill 和两个节点到 `delivery/` |
| `bash benchmark-pamm/scripts/dora-service.sh stop` | 关闭空闲的项目专用 Dora 服务 |

离线动作对照使用 Franka 样本。设置 `BP_OBSERVATION` 后执行安装，或将 NPZ 文件放到 `resources/observation.npz`。样本包含 `observation/image` 和 `observation/wrist_image` 两路 224×224×3 的 uint8 图像、20 维 `observation/state` 和标量字符串 `prompt`。执行 `FORCE_PARITY=1 bash benchmark-pamm/scripts/parity.sh`，查看 `runs/parity/<variant>/result.json` 中的误差和输入摘要。

源码固定到 [PAMM 9cbb3d9](https://github.com/HCPLab-SYSU/PAMM/tree/9cbb3d9397019959fc388157b3b5053e69cc16f5)，模型固定到 [Franka π0.5 4d88ea0](https://huggingface.co/pamm-project/pamm-franka-simulation-pi0.5/tree/4d88ea0e3788a59189350130781f6d24d7cb17a8)。依赖清单见 [locks](locks/)，上游组件及模型条款见 [第三方声明](THIRD_PARTY_NOTICES.md)。

## 平台登记

[登记指南](registration/README.md) 介绍两个节点各自的源码和登记参数、Skill 原包构建、真实仿真录像和离线校验。
