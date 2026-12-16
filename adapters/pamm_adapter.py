"""Adapter over the frozen public PAMM catalogs and simulator."""

import time
from functools import lru_cache

from pamm.policy_contract import native_action, open_env, policy_input, scene_prompt, severe_events
from pamm.suite import load_suite, select_rows, suite_digest

from _core.adapter import StepOutcome
from _core.contract import CAMERAS, ROOT, STATE


@lru_cache(maxsize=2)
def catalog(suite):
    raw = load_suite(suite)
    return select_rows(suite, catalog=raw), suite_digest(raw)


class PAMMAdapter:
    INSTRUCTION_AFTER_RESET = True
    RECORD_FPS = 20
    action_dim = 12

    def __init__(self, suite="agent40", max_steps=None):
        self.suite = suite
        self.rows, self.digest = catalog(suite)
        self.max_steps = max_steps
        self.env = None

    @property
    def num_tasks(self):
        return len(self.rows)

    def num_init_states(self, task_id):
        return 1

    def task_language(self, task_id):
        return self.rows[task_id]["id"]

    def current_instruction(self):
        return self.prompt

    def state_joint_names(self):
        return list(STATE)

    def camera_ids(self):
        return list(CAMERAS)

    def to_state(self, obs):
        return obs["state"]

    def to_images(self, obs):
        return {"image/main": obs["image"], "image/second": obs["wrist_image"]}

    def reset_episode(self, task_id, init_state_id, run_index, episode_seed):
        from pamm.readonly_assets import install

        self.close()
        if init_state_id != 0 or not 0 <= task_id < self.num_tasks:
            raise ValueError("Invalid catalog index")
        install(ROOT / "cache" / "mjcf")
        self.row = row = self.rows[task_id]
        self.seed = episode_seed
        t = time.monotonic()
        self.env, obs, self.info = open_env(row["config"], "annotate_v2", self.max_steps)
        self.reset_seconds = time.monotonic() - t
        self.prompt = scene_prompt(self.env)
        self.meta = self.env.action_metadata()
        if (
            self.meta["dimension"] != 12
            or self.meta["mode_index"] != 11
            or self.meta["frequency_hz"] != 20
        ):
            raise ValueError("PandaOmron action contract changed")
        self.clipped = 0
        self.started = time.monotonic()
        return obs

    def frame(self, obs):
        packet = policy_input(obs, self.prompt)
        packet["prompt"] = str(packet["prompt"].item())
        return packet

    def step(self, action):
        applied, n = native_action(action, self.meta)
        self.clipped += n
        obs, reward, terminated, truncated, self.info = self.env.step(applied)
        return StepOutcome(obs, reward, bool(terminated or truncated), bool(self.info["success"]))

    def export(self, directory, policy, decisions, seconds, options):
        from pamm.evaluation_metrics import evaluate_export
        from pamm.interactive_env import jsonable

        row = self.row
        info = self.info
        objects = info["objects"]
        success = bool(info["success"])
        severe = len(severe_events(info))
        report = dict(
            schema="mm-policy-eval/1",
            request=row["id"],
            split=row["split"],
            suite=self.suite,
            target=row["config"]["target"],
            n_objects=row["config"]["n_tidy"],
            layout_id=row["layout_id"],
            group=row.get("group"),
            case_index=row.get("case_index"),
            training_demonstration=row["training_demonstration"],
            initial_state_id=self.env.initial_state_id,
            room_identity=self.env.room_identity,
            prompt=self.prompt,
            policy=policy,
            policy_seed=self.seed,
            max_steps=self.env.max_steps,
            chunk=10,
            contact_response="annotate_v2",
            reset_seconds=self.reset_seconds,
            success=success,
            clean_success=success and not severe,
            end_reason=info["end_reason"],
            steps=int(info["step"]),
            decisions=decisions,
            homes=sum(o["home"] is True for o in objects.values()),
            objects=len(objects),
            takes=self.env.observer.takes,
            severe_events=severe,
            quality=info["quality"],
            clipped_components=self.clipped,
            inference_seconds=seconds,
            rollout_seconds=time.monotonic() - self.started,
        )
        path = directory / "trajectory"
        report["export"] = self.env.export(path)
        report["metrics"] = evaluate_export(
            path, directory, env=self.env, spl=options["spl"], ne=options["ne"]
        )
        return jsonable(report)

    def aggregate(self, episode_metrics):
        scored = [m for m in episode_metrics if "success" in m]
        rate = sum(bool(m["success"]) for m in scored) / len(scored) if scored else None
        return {"name": "success_rate", "value": rate, "max": 1.0}, {"scored_episodes": len(scored)}

    def close(self):
        if self.env is not None:
            env, self.env = self.env, None
            env.close()
