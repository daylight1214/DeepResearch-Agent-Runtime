"""生成项目文档配图：主流程、分阶段实验及失败边界，不调用外部API。

实验图直接读取docs/evidence/summary.json；不使用测试数量替代研究准确率。
matplotlib仅供文档绘图使用，不属于主项目运行依赖。SVG嵌入字形以便跨机器阅读，
可选PNG预览写入用户指定目录，默认只交付docs/assets中的三个SVG。
"""

import argparse
from pathlib import Path
import json
import os
from statistics import median

# 默认缓存留在项目忽略目录，避免受限环境写用户目录；尊重调用方显式配置。
ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("MPLCONFIGDIR", str(ROOT / "logs/project-figures/mpl-cache"))

import matplotlib

matplotlib.use("Agg")
from matplotlib import font_manager
from matplotlib import pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


INK, MUTED = "#172B42", "#54687D"
BLUE, TEAL, GRAY, ORANGE = "#3169A0", "#168578", "#A6B3C2", "#BB6B2B"


def configure_font(path: Path | None):
    """选择可用中文字体；缺失时明确说明，避免生成缺字但声称可读的图片。"""
    candidates = [path] if path else [Path("C:/Windows/Fonts/msyh.ttc"), Path("C:/Windows/Fonts/simhei.ttf")]
    selected = next((item for item in candidates if item and item.is_file()), None)
    if selected:
        font_manager.fontManager.addfont(str(selected))
        family = font_manager.FontProperties(fname=selected).get_name()
    else:
        available = {font.name for font in font_manager.fontManager.ttflist}
        family = next((name for name in ["Noto Sans CJK SC", "Microsoft YaHei", "SimHei"] if name in available), None)
        if not family:
            raise RuntimeError("缺少中文字体，请用--font指定中文TTF/TTC字体文件")
    plt.rcParams.update({"font.family": family, "font.size": 12, "text.color": INK,
                         "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                         "axes.unicode_minus": False, "svg.fonttype": "path",
                         "svg.hashsalt": "deepresearch-project-figures-v1"})


def box(ax, x, y, width, height, title, body, color=TEAL):
    """绘制职责卡片，标题与说明分开，保持流程图的字号和留白一致。"""
    ax.add_patch(FancyBboxPatch((x, y), width, height, boxstyle="round,pad=0.04,rounding_size=0.12",
                               facecolor="#F6FAFD" if color == BLUE else "#F0F8F5",
                               edgecolor=color, linewidth=1.3))
    ax.text(x + width / 2, y + height * 0.72, title, ha="center", va="center",
            fontsize=13, weight="bold", color=color)
    ax.text(x + width / 2, y + height * 0.29, body, ha="center", va="center", fontsize=10.5,
            linespacing=1.6, color=INK)


def arrow(ax, start, end, label=None, label_at=None, *, dashed=False, two_way=False, connection="arc3"):
    """实线表达执行/资料流，虚线表达可选接入；标签坐标显式给出以避免压线。"""
    ax.add_patch(FancyArrowPatch(start, end, arrowstyle="<->" if two_way else "-|>", mutation_scale=14,
                                linewidth=1.25, color=MUTED, linestyle="--" if dashed else "-",
                                connectionstyle=connection))
    if label and label_at:
        ax.text(*label_at, label, fontsize=10, color=MUTED, ha="center", va="center",
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.5})


def architecture():
    """按真实Supervisor循环画主流程，Memory与追踪注明接入点及可选边界。"""
    fig, ax = plt.subplots(figsize=(15.8, 9.8))
    fig.subplots_adjust(left=0.02, right=0.98, bottom=0.025, top=0.98)
    ax.set(xlim=(0, 15.8), ylim=(0, 10))
    ax.axis("off")
    ax.text(0.4, 9.5, "DeepResearch Agent Runtime", fontsize=25, weight="bold")
    ax.text(0.4, 9.0, "保留上游研究编排，在执行、证据与任务边界接入五个核心模块", color=MUTED, fontsize=13)
    ax.text(0.4, 8.55, "蓝色：沿用的研究主线    绿色：二开能力或增强出口", color=MUTED, fontsize=11)
    box(ax, 0.4, 7.05, 2.0, 1.1, "用户问题", "研究主题与要求", BLUE)
    box(ax, 3.05, 7.05, 2.5, 1.1, "澄清 / 研究简述", "确认范围与研究任务", BLUE)
    box(ax, 6.2, 7.05, 2.55, 1.1, "Supervisor", "分派研究 · 汇总笔记", BLUE)
    box(ax, 11.7, 7.05, 3.25, 1.1, "报告生成与校验", "实际来源 · 篇幅 · 完整性")
    arrow(ax, (2.4, 7.6), (3.05, 7.6))
    arrow(ax, (5.55, 7.6), (6.2, 7.6))
    arrow(ax, (8.75, 7.6), (11.7, 7.6), "研究完成", (10.2, 7.85))
    box(ax, 6.2, 5.05, 2.55, 1.1, "Researcher", "检索、工具调用与研究", BLUE)
    box(ax, 11.7, 5.05, 3.25, 1.1, "③ Context Manager", "只读证据 · 去重 · 压缩保护")
    arrow(ax, (7.48, 7.05), (7.48, 6.15), "分派子任务", (6.6, 6.6))
    arrow(ax, (8.75, 5.6), (11.7, 5.6), "研究资料", (10.2, 5.85))
    arrow(ax, (11.7, 6.0), (8.75, 7.25), "压缩笔记返回", (10.4, 6.7), connection="angle3,angleA=90,angleB=0")
    box(ax, 6.2, 3.15, 2.55, 1.1, "① Tool Runtime", "统一结果 · 超时 · 批内并发")
    box(ax, 11.7, 3.15, 3.25, 1.1, "② MCP Manager", "多HTTP服务 · 白名单 · 适配")
    box(ax, 11.7, 1.5, 3.25, 1.0, "内置 / MCP 工具", "实际执行并返回工具结果", BLUE)
    arrow(ax, (7.48, 5.05), (7.48, 4.25), two_way=True)
    arrow(ax, (11.7, 3.7), (8.75, 3.7), "发现后接入", (10.2, 3.95), dashed=True)
    arrow(ax, (13.3, 3.15), (13.3, 2.5), "工具发现", (14.2, 2.83), dashed=True)
    arrow(ax, (7.48, 3.15), (11.7, 2.0), "调用 / 结果", (9.5, 2.75), two_way=True, connection="angle3,angleA=-90,angleB=180")
    box(ax, 0.4, 4.65, 4.55, 1.35, "④ Memory Manager（可选）", "简述后召回 · 合规报告后保存\nSQLite持久化 · 用户隔离 · 词面检索")
    arrow(ax, (4.3, 6.0), (4.3, 7.05), "历史参考", (3.45, 6.5), dashed=True)
    ax.text(0.55, 3.85, "成功路径：通过交付校验后返回报告\n失败路径：关键失败明确终止，不保存失败报告\n记忆故障：可选存储降级，保留有效报告", fontsize=11, color=MUTED, linespacing=1.9, va="top")
    box(ax, 0.4, 0.15, 14.55, 0.95, "⑤ Reliability & Observability（可选本地追踪）",
        "关联run / node / model / tool，记录状态、耗时与错误码；不记录凭据、请求正文或异常原文")
    return fig


def clean_axes(ax):
    """让数量图使用从零开始的纵轴，去除装饰，便于准确比较。"""
    ax.spines[["top", "right"]].set_visible(False)
    ax.spines[["bottom", "left"]].set_color("#D3DCE5")
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#E7EDF2", linewidth=0.8)
    ax.tick_params(length=0, pad=7)


def evidence(data):
    """从公开摘要计算图上每个数字；不同实验分面，明确展示新增成本。"""
    groups = {name: [row for row in data["source_refinement_trials"] if row["variant"] == name]
              for name in ("baseline", "current")}
    fixed = {name: sorted([row for row in data["fixed_repeated_context_trials"] if row["arm"] == name],
                          key=lambda row: row["repeat"]) for name in ("legacy", "current")}
    assert len(groups["baseline"]) == len(groups["current"]) == 4
    assert len(fixed["legacy"]) == len(fixed["current"]) == 2
    fig, axes = plt.subplots(2, 2, figsize=(15, 10.6))
    fig.subplots_adjust(left=0.075, right=0.97, bottom=0.18, top=0.83, hspace=0.55, wspace=0.3)
    fig.text(0.055, 0.96, "已测改善与代价", fontsize=24, weight="bold")
    fig.text(0.055, 0.918, "分阶段证据概览  |  灰：阶段旧版    绿：阶段改造后    橙：新增成本", color=MUTED, fontsize=12)
    fig.text(0.055, 0.879, "这些是约束通过与信息保留结果；事实准确率未测，不能合并成整体质量提升率。", fontsize=12, color=ORANGE)
    ax = axes[0, 0]
    functions = [lambda row: row["source_policy_passed"], lambda row: row["report_cjk_chars"] <= 500,
                 lambda row: row["accepted_compression_complete"]]
    for offset, (name, color) in zip((-0.18, 0.18), (("baseline", GRAY), ("current", TEAL))):
        values = [sum(function(row) for row in groups[name]) for function in functions]
        bars = ax.bar([i + offset for i in range(3)], values, width=0.32, color=color)
        ax.bar_label(bars, labels=[f"{value}/4" for value in values], padding=4, fontsize=11, color=INK)
    ax.set_title("A  真实研究：交付约束通过", loc="left", pad=17, fontsize=14, weight="bold")
    ax.set_xticks(range(3), ["来源约束", "≤500汉字", "接纳压缩完整"])
    ax.set(ylim=(0, 4.8), yticks=range(5), ylabel="通过运行数（每组4次）")
    ax = axes[0, 1]
    for offset, (name, color) in zip((-0.18, 0.18), (("legacy", GRAY), ("current", TEAL))):
        values = [row["review"]["notes_supported_facts"] for row in fixed[name]]
        bars = ax.bar([i + offset for i in range(2)], values, width=0.32, color=color)
        ax.bar_label(bars, labels=[f"{value}/8" for value in values], padding=4, fontsize=11, color=INK)
    ax.set_title("B  固定资料：笔记八项事实覆盖", loc="left", pad=17, fontsize=14, weight="bold")
    ax.set_xticks(range(2), ["重复1", "重复2"])
    ax.set(ylim=(0, 9.6), yticks=range(0, 9, 2), ylabel="保留项数（助手复核，非独立盲评）")
    ax = axes[1, 0]
    before, after = groups["baseline"], groups["current"]
    pairs = [(median(row["elapsed_seconds"] for row in before), median(row["elapsed_seconds"] for row in after)),
             (sum(row["input_tokens"] + row["output_tokens"] for row in before),
              sum(row["input_tokens"] + row["output_tokens"] for row in after)),
             (sum(row["search_calls"] for row in before), sum(row["search_calls"] for row in after))]
    ratios = [new / old * 100 for old, new in pairs]
    ax.bar([i - 0.18 for i in range(3)], [100] * 3, width=0.32, color=GRAY)
    bars = ax.bar([i + 0.18 for i in range(3)], ratios, width=0.32, color=ORANGE)
    ax.bar_label(bars, labels=[f"{value:.1f}" for value in ratios], padding=4, fontsize=11, color=INK)
    ax.set_title("C  同一真实研究实验：成本增加", loc="left", pad=17, fontsize=14, weight="bold")
    ax.set_xticks(range(3), [f"耗时中位数\n{pairs[0][0]:.3f}→{pairs[0][1]:.3f}s",
                            f"观测Token总量\n{pairs[1][0]}→{pairs[1][1]}",
                            f"搜索次数\n{pairs[2][0]}→{pairs[2][1]}"])
    ax.tick_params(axis="x", labelsize=10)
    ax.set(ylim=(0, 285), ylabel="相对指数（阶段旧版=100）")
    ax = axes[1, 1]
    values = [row["first_input_tokens"] for name in ("legacy", "current") for row in fixed[name]]
    bars = ax.bar(range(4), values, color=[GRAY, GRAY, TEAL, TEAL], width=0.6)
    ax.bar_label(bars, labels=[str(value) for value in values], padding=4, fontsize=11, color=INK)
    ax.set_title("D  同一固定资料实验：压缩输入", loc="left", pad=17, fontsize=14, weight="bold")
    ax.set_xticks(range(4), ["旧版1", "旧版2", "改造后1", "改造后2"])
    ax.set(ylim=(0, 3100), ylabel="首次压缩输入Token（非全流程用量）")
    for ax in axes.flat:
        clean_axes(ax)
    fig.text(0.055, 0.09, "A/C：两主题×两重复，每组4次真实模型/搜索；B/D：固定重复资料，每组2次，属于另一阶段基线。", fontsize=11, color=MUTED)
    fig.text(0.055, 0.055, "仅去重对照为816 Token且保留八项；未证明只读投影的额外语义收益。后续紧凑包装1011→948，不在本图混算。", fontsize=10.5, color=MUTED)
    fig.text(0.055, 0.022, "数据来源：docs/evidence/summary.json  |  不代表最终五模块全开后的统一A/B或通用事实准确率。", fontsize=10.5, color=MUTED)
    return fig


def failure_boundary():
    """展示已被故障测试验证的前后差异，避免把安全失败误称为研究完成。"""
    fig, ax = plt.subplots(figsize=(15, 5.3))
    fig.subplots_adjust(left=0.02, right=0.98, bottom=0.03, top=0.98)
    ax.set(xlim=(0, 15), ylim=(0, 5.3))
    ax.axis("off")
    ax.text(0.3, 4.85, "关键失败的处理边界", fontsize=23, weight="bold")
    ax.text(0.3, 4.35, "同输入故障对照：运行结束不等于研究成功", fontsize=12, color=MUTED)
    box(ax, 0.3, 1.5, 6.6, 2.2, "修改前：失败可能正常返回", "研究异常 → Supervisor返回END\n报告异常 → 错误原文写入final_report", color=BLUE)
    box(ax, 8.1, 1.5, 6.6, 2.2, "修改后：安全失败到达调用方", "研究异常 → 取消并等待其他研究任务\n报告异常 / 空白 / 请求超限 → 安全错误码")
    arrow(ax, (6.9, 2.6), (8.1, 2.6))
    ax.text(0.45, 0.85, "结果：可能继续写作，或把错误当作报告返回", color=ORANGE, fontsize=11)
    ax.text(8.2, 0.85, "结果：停止下游，不保存失败报告，根追踪为error", color=TEAL, fontsize=11)
    ax.text(0.3, 0.2, "可恢复工具错误仍可继续研究；可选记忆故障仍降级。来源/篇幅/输出完整性保留有限修正。", color=MUTED, fontsize=11)
    return fig


def main():
    """生成可分享SVG；预览PNG与依赖均可留在logs，不增加主项目依赖。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs/assets")
    parser.add_argument("--preview-dir", type=Path)
    parser.add_argument("--font", type=Path)
    args = parser.parse_args()
    configure_font(args.font)
    data = json.loads((ROOT / "docs/evidence/summary.json").read_text(encoding="utf-8"))
    figures = {"runtime-overview": architecture(), "evaluation-evidence": evidence(data),
               "failure-boundary": failure_boundary()}
    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.preview_dir:
        args.preview_dir.mkdir(parents=True, exist_ok=True)
    for name, figure in figures.items():
        # 删除时间元数据并固定SVG哈希盐，便于从相同证据重新生成并比较文件。
        svg_path = args.output_dir / f"{name}.svg"
        figure.savefig(svg_path, facecolor="white", metadata={"Date": None})
        # 绘图库的路径行默认带尾空格；保留换行分隔坐标，仅清理行尾空白，避免Git检查噪声。
        svg_path.write_text("\n".join(line.rstrip() for line in svg_path.read_text(encoding="utf-8").splitlines()) + "\n",
                            encoding="utf-8", newline="\n")
        if args.preview_dir:
            figure.savefig(args.preview_dir / f"{name}.png", dpi=110, facecolor="white")
        plt.close(figure)
    print(json.dumps({"generated": sorted(figures), "data": "docs/evidence/summary.json",
                      "external_api_calls": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
