"""评测 CLI 骨架（S0）。

S0 只提供参数与输出目录约定，不伪造评测结果。
真实运行器在 S1 接入数据集与指标。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from flow_agent.config import get_settings


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(
        prog="flow-eval",
        description="flow-agent 回放评测（S0 骨架）",
    )
    parser.add_argument("--dataset", default="eval/datasets/v1", help="数据集目录")
    parser.add_argument(
        "--set", dest="dataset_set", default=None, help="只跑某个集合，如 leave-40"
    )
    parser.add_argument("--out", default=settings.eval_output_dir, help="输出目录")
    parser.add_argument("--now", default=settings.eval_now, help="固定时间基准")
    parser.add_argument("--seed", type=int, default=settings.eval_seed, help="随机种子")
    parser.add_argument("--dry-run", action="store_true", help="只检查参数，不执行")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    dataset = Path(args.dataset)
    out = Path(args.out)

    if args.dry_run:
        out.mkdir(parents=True, exist_ok=True)
        print("flow-eval S0 骨架")
        print(f"  dataset={dataset} exists={dataset.exists()}")
        print(f"  set={args.dataset_set or 'all'} now={args.now} seed={args.seed}")
        print(f"  out={out}")
        print("  真实指标运行器在 S1 接入；本命令不生成评测结果。")
        return 0

    print("flow-eval 尚未实现（S0）。请先完成 S1 的规则层与数据集。", flush=True)
    print("可用 --dry-run 检查参数。", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
