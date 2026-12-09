#!/usr/bin/env python3
"""Synthetic loop-controller lab using only the Python standard library."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from typing import Optional

ITERATION_COST = 0.002


@dataclass(frozen=True)
class Fault:
    kind: str


@dataclass(frozen=True)
class Task:
    task_id: str
    name: str
    steps: tuple[str, ...]
    fault: Optional[Fault] = None


@dataclass
class Outcome:
    task: Task
    path: list[str] = field(default_factory=list)
    iterations: int = 0
    cost: float = 0.0
    outcome: str = "stopped"
    reason: str = "cap"
    repairs_tried: int = 0
    repairs_fixed: int = 0
    false_finish: bool = False


TASKS = (
    Task("T01", "Order status", ("order",)),
    Task("T02", "Stock check", ("inventory",)),
    Task("T03", "Late delivery fee", ("order", "carrier", "policy", "ticket")),
    Task("T04", "Price question", ("price",)),
    Task("T05", "Stock with a flaky tool", ("inventory",), Fault("flaky_inventory")),
    Task("T06", "Carrier tool down", ("order", "carrier"), Fault("dead_carrier")),
    Task("T07", "Refund with a wrong first answer", ("order", "policy", "ticket"), Fault("repair_once")),
    Task("T08", "Refund that cannot be fixed", ("order", "policy", "ticket"), Fault("repair_always_wrong")),
    Task("T09", "Long five-step task", ("order", "inventory", "carrier", "policy", "ticket")),
    Task("T10", "Order status", ("order",)),
    Task("T11", "Policy question", ("policy",)),
    Task("T12", "Damaged item", ("order", "policy", "ticket")),
    Task("T13", "Inventory search wanders", ("inventory",), Fault("wandering_inventory")),
)


def call_tool(task: Task, step: str, call_number: int) -> tuple[bool, str]:
    """Return a deterministic result and the displayed tool-call path."""
    if task.fault is None:
        return True, step
    if task.fault.kind == "flaky_inventory":
        return call_number > 1, step
    if task.fault.kind == "dead_carrier":
        return step != "carrier", step
    if task.fault.kind == "wandering_inventory":
        return False, f"inventory(store-{call_number})"
    return True, step


def answer_is_correct(task: Task, repairs_tried: int) -> bool:
    if task.fault is None or task.fault.kind not in {"repair_once", "repair_always_wrong"}:
        return True
    return task.fault.kind == "repair_once" and repairs_tried >= 1


def run_task(task: Task, max_iter: int, stuck_limit: int, budget: float, repairs: int, verify: bool) -> Outcome:
    result = Outcome(task)
    step_index = 0
    failed_in_a_row = 0
    last_failed_call: Optional[str] = None
    tool_calls = 0

    while step_index < len(task.steps):
        if result.iterations >= max_iter:
            result.reason = "cap"
            return result
        if result.cost + ITERATION_COST > budget + 1e-12:
            result.reason = "budget"
            return result

        step = task.steps[step_index]
        result.iterations += 1
        result.cost += ITERATION_COST
        tool_calls += 1
        success, call_name = call_tool(task, step, tool_calls)
        result.path.append(call_name)

        if success:
            step_index += 1
            failed_in_a_row = 0
            last_failed_call = None
        else:
            failed_call = call_name
            if failed_call == last_failed_call:
                failed_in_a_row += 1
            else:
                failed_in_a_row = 1
            last_failed_call = failed_call
            if stuck_limit and failed_in_a_row >= stuck_limit:
                result.reason = "stuck"
                return result

    if not verify:
        result.outcome = "resolved"
        result.reason = "resolved"
        result.false_finish = not answer_is_correct(task, 0)
        return result

    while not answer_is_correct(task, result.repairs_tried):
        if result.repairs_tried >= repairs:
            result.outcome = "handover"
            result.reason = "verify_failed"
            return result
        if result.iterations >= max_iter:
            result.reason = "cap"
            return result
        if result.cost + ITERATION_COST > budget + 1e-12:
            result.reason = "budget"
            return result
        result.repairs_tried += 1
        result.iterations += 1
        result.cost += ITERATION_COST
        if answer_is_correct(task, result.repairs_tried):
            result.repairs_fixed += 1

    result.outcome = "resolved"
    result.reason = "resolved"
    return result


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def evaluate(outcomes: list[Outcome], verify: bool) -> tuple[list[tuple[str, str, str]], str]:
    total = len(outcomes)
    resolved = sum(item.outcome == "resolved" for item in outcomes)
    stopped = sum(item.outcome == "stopped" for item in outcomes)
    repairs_tried = sum(item.repairs_tried for item in outcomes)
    repairs_fixed = sum(item.repairs_fixed for item in outcomes)
    false_finishes = sum(item.false_finish for item in outcomes)
    resolution_rate = resolved / total if total else 0.0
    resolved_iterations = [item.iterations for item in outcomes if item.outcome == "resolved"]
    avg_resolved_iterations = sum(resolved_iterations) / len(resolved_iterations) if resolved_iterations else float("inf")
    runaway_rate = stopped / total if total else 0.0
    repair_rate = repairs_fixed / repairs_tried if repairs_tried else 1.0
    cost_per_resolved = sum(item.cost for item in outcomes) / resolved if resolved else float("inf")

    rows = [
        ("Resolution within cap", f">= 90% ({pct(resolution_rate)})", resolution_rate >= 0.90),
        ("Iterations per resolved task", f"<= 5 ({avg_resolved_iterations:.2f})", avg_resolved_iterations <= 5),
        ("Stuck or runaway rate", f"<= 2% ({pct(runaway_rate)})", runaway_rate <= 0.02),
        ("Repair success", f">= 70% ({pct(repair_rate)})", repair_rate >= 0.70),
        ("Cost per resolved task", f"<= $0.010 (${cost_per_resolved:.3f})", cost_per_resolved <= 0.010),
        ("False finishes", f"= 0 ({false_finishes})", false_finishes == 0),
    ]
    verdict = "RED" if false_finishes else "GREEN" if all(passed for _, _, passed in rows) else "AMBER"
    return rows, verdict


def print_run(outcomes: list[Outcome], verify: bool) -> None:
    for item in outcomes:
        print(f"{item.task.task_id} {' -> '.join(item.path)} | {item.outcome} ({item.reason})")
    rows, verdict = evaluate(outcomes, verify)
    print("\nKPI")
    for label, value, passed in rows:
        print(f"{'PASS' if passed else 'FAIL'} | {label}: {value}")
    print(f"VERDICT: {verdict}")


def run_command(args: argparse.Namespace) -> int:
    outcomes = [run_task(task, args.max_iter, args.stuck, args.budget, args.repairs, not args.no_verify) for task in TASKS]
    print_run(outcomes, not args.no_verify)
    return 0


def check_command() -> int:
    dead = run_task(TASKS[5], 6, 3, 0.010, 2, True)
    verify_on = run_task(TASKS[6], 6, 3, 0.010, 2, True)
    verify_off = run_task(TASKS[6], 6, 3, 0.010, 2, False)
    normal_cap = [run_task(task, 6, 3, 0.010, 2, True) for task in TASKS]
    low_cap = [run_task(task, 2, 3, 0.010, 2, True) for task in TASKS]
    checks = [
        ("dead tool stops as stuck after 3 calls", dead.reason == "stuck" and dead.path.count("carrier") == 3),
        ("verifier on has 0 false finishes", not verify_on.false_finish),
        ("verifier off has 2 false finishes", verify_off.false_finish and sum(run_task(task, 6, 3, 0.010, 2, False).false_finish for task in TASKS) == 2),
        ("lower iteration cap lowers resolution", sum(item.outcome == "resolved" for item in low_cap) < sum(item.outcome == "resolved" for item in normal_cap)),
    ]
    passed = True
    for label, check in checks:
        print(f"{'PASS' if check else 'FAIL'} | {label}")
        passed = passed and check
    return 0 if passed else 1


def parser() -> argparse.ArgumentParser:
    command_parser = argparse.ArgumentParser(description="Synthetic observe-plan-act-check loop lab")
    subparsers = command_parser.add_subparsers(dest="command", required=True)
    run_parser = subparsers.add_parser("run")
    run_parser.add_argument("--max-iter", type=int, default=6)
    run_parser.add_argument("--stuck", type=int, default=3)
    run_parser.add_argument("--budget", type=float, default=0.010)
    run_parser.add_argument("--repairs", type=int, default=2)
    run_parser.add_argument("--no-verify", action="store_true")
    subparsers.add_parser("check")
    return command_parser


def main() -> int:
    args = parser().parse_args()
    if args.command == "run":
        return run_command(args)
    return check_command()


if __name__ == "__main__":
    sys.exit(main())
