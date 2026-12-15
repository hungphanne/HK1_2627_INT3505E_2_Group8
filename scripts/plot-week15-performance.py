"""Generate reproducible PNG charts from Locust benchmark summary.json."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def _tier_label(tier: dict) -> str:
    name = tier["name"]
    mapping = {
        "smoke": "Smoke\n(5u, 30s)",
        "tier_10u_60s": "10u\n(60s)",
        "tier_50u_120s_run1": "50u Run 1\n(120s)",
        "tier_50u_120s_run2": "50u Run 2\n(120s)",
        "tier_100u_120s": "100u\n(120s)",
    }
    return mapping.get(name, f"{name}\n({tier['users']}u)")


def plot_charts(summary_path: Path, out_dir: Path) -> list[Path]:
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    tiers = [t for t in summary["tiers"] if not t.get("warmup_only")]
    out_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    labels = [_tier_label(t) for t in tiers]
    x = list(range(len(tiers)))
    p50 = [t["aggregated"]["p50_ms"] for t in tiers]
    p95 = [t["aggregated"]["p95_ms"] for t in tiers]
    rps = [t["aggregated"]["rps"] for t in tiers]
    err = [t["aggregated"]["error_rate_pct"] for t in tiers]

    # 1. Latency p50 & p95 across tiers
    fig, ax = plt.subplots(figsize=(9, 4.8), dpi=150)
    width = 0.36
    b1 = ax.bar([i - width / 2 for i in x], p50, width, label="p50 (ms)", color="#2563eb")
    b2 = ax.bar([i + width / 2 for i in x], p95, width, label="p95 (ms)", color="#dc2626")
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(f"{h:.0f}", xy=(bar.get_x() + bar.get_width() / 2, h),
                        xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Response Time (ms)")
    ax.set_title("HotelGenie API Latency (p50 vs p95) Across Concurrent Load Tiers")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend()
    fig.tight_layout()
    p1 = out_dir / "latency_by_tier.png"
    fig.savefig(p1)
    plt.close(fig)
    generated.append(p1)

    # 2. Throughput (RPS) & Error Rate (%)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.6), dpi=150)
    b_rps = ax1.bar(x, rps, color="#059669", width=0.52)
    for bar in b_rps:
        h = bar.get_height()
        ax1.annotate(f"{h:.1f}", xy=(bar.get_x() + bar.get_width() / 2, h),
                     xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=8)
    ax1.set_ylabel("Throughput (Requests / sec)")
    ax1.set_title("Throughput (RPS) by Load Tier")
    ax1.grid(axis="y", linestyle="--", alpha=0.4)

    b_err = ax2.bar(x, err, color="#d97706", width=0.52)
    for bar in b_err:
        h = bar.get_height()
        ax2.annotate(f"{h:.2f}%", xy=(bar.get_x() + bar.get_width() / 2, h),
                     xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8)
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=8)
    ax2.set_ylabel("HTTP Failure Rate (%)")
    ax2.set_title("Error Rate (%) by Load Tier")
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    fig.tight_layout()
    p2 = out_dir / "throughput_and_errors.png"
    fig.savefig(p2)
    plt.close(fig)
    generated.append(p2)

    # 3. Per-endpoint p95 comparison (50u Run 1 vs 100u, or highest two tiers)
    ref_tiers = [t for t in tiers if t["name"] in ("tier_50u_120s_run1", "tier_100u_120s")]
    if len(ref_tiers) < 2 and len(tiers) >= 2:
        ref_tiers = tiers[-2:]
    if ref_tiers:
        ep_names = sorted({f"{e['type']} {e['name']}" for t in ref_tiers for e in t["endpoints"]})
        y = list(range(len(ep_names)))
        fig, ax = plt.subplots(figsize=(10, max(4.5, 0.7 * len(ep_names))), dpi=150)
        h = 0.36
        colors = ["#2563eb", "#dc2626"]
        for idx, t in enumerate(ref_tiers):
            by_ep = {f"{e['type']} {e['name']}": e["p95_ms"] for e in t["endpoints"]}
            vals = [by_ep.get(name, 0.0) for name in ep_names]
            offset = -h / 2 if idx == 0 else h / 2
            bars = ax.barh([i + offset for i in y], vals, height=h, label=f"{t['name']} ({t['users']}u)", color=colors[idx % len(colors)])
            for bar in bars:
                w = bar.get_width()
                ax.annotate(f"{w:.0f} ms", xy=(w, bar.get_y() + bar.get_height() / 2),
                            xytext=(4, 0), textcoords="offset points", ha="left", va="center", fontsize=8)
        ax.set_yticks(y)
        ax.set_yticklabels(ep_names, fontsize=8)
        ax.set_xlabel("p95 Response Time (ms)")
        ax.set_title("Per-Endpoint p95 Latency Comparison Under High Load")
        ax.grid(axis="x", linestyle="--", alpha=0.4)
        ax.legend()
        fig.tight_layout()
        p3 = out_dir / "endpoint_p95_comparison.png"
        fig.savefig(p3)
        plt.close(fig)
        generated.append(p3)

    return generated


def main() -> int:
    parser = argparse.ArgumentParser(description="Plot performance charts from summary.json")
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    paths = plot_charts(args.summary, args.out_dir)
    for p in paths:
        print(f"Generated chart: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
