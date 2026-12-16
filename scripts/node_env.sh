#!/usr/bin/env bash
# $1 selects the isolated Python runtime. BP_CODE can point at unpacked node code.
source "$BP_ROOT/environments/activate.sh"
export BP_CODE="${BP_CODE:-$BP_ROOT/benchmark-pamm}"
export PYTHONPATH="$BP_CODE:$BP_ROOT/environments/forge:$BP_SOURCE:$BP_SOURCE/collection"
export BP_PYTHON="$BP_ROOT/environments/$1/bin/python"
if [[ $1 == sim ]]; then
  export MUJOCO_GL=egl PYOPENGL_PLATFORM=egl
  export MUJOCO_EGL_DEVICE_ID="${BP_SIM_GPU:-${BP_GPU:-2}}"
  export LD_LIBRARY_PATH="$BP_ROOT/resources/simulator/deps/sys_libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_KEY_1=safe.directory
  export GIT_CONFIG_VALUE_0="$(realpath "$BP_ROOT/resources/simulator/deps/robocasa")"
  export GIT_CONFIG_VALUE_1="$(realpath "$BP_ROOT/resources/simulator/deps/robosuite")"
else
  export CUDA_VISIBLE_DEVICES="${BP_GPU:-2}"
  source "$BP_SOURCE/training/simulation/env.sh"
fi
