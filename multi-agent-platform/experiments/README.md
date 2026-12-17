# 报告实验脚本

所有脚本都放在 `multi-agent-platform/experiments/` 下，用项目自己的 `.venv` 运行，命令都在 `multi-agent-platform/` 目录下执行。
脚本只读取和调用平台现有的代码，不改平台本身。

## 放置文件

压缩包里的两个文件夹对应仓库里的同名路径，解压后覆盖到 `multi-agent-platform/` 下：

```
multi-agent-platform/
├── experiments/          ← 新增：本目录
└── docs/report/          ← 覆盖：main.tex、refs.bib、results.tex（改了一句）、generated/、figures/fig_time.pdf
```

`docs/report/figures/` 里原有的两张 git 截图保留不动，报告会继续引用它们。

## 一键运行

```bash
cd multi-agent-platform
bash experiments/run_all.sh                       # 全部跑完并更新报告表格和图
LLM_PROVIDER=mock bash experiments/run_all.sh     # 先用假模型试跑一遍（不花 API，约 1 分钟），确认环境没问题
```

可选环境变量：`REPEATS=2`（每个条件重复次数）、`JOBS=3`（并行场景数，遇到限流就调小）、`SCEN_DIR=../Mid_Test`、
`INCLASS`（默认 `../Final_Test/task_package_9_reusable_cup`，即 final test；设为空字符串则跳过）。
Test 9 只参加最终重跑，不参加记忆对照。

**先把压缩包里的 `Final_Test/` 文件夹放到仓库根目录**，和 `Mid_Test/` 并列。

**试跑完记得删掉 `experiments/results/`**，否则正式运行会把假数据当作已完成的结果跳过。

## 每一步做什么

| 步骤 | 内容 | 用 API? | 时间 |
|---|---|---|---|
| 1 | `isolation_probe.py`：17 种越权尝试是否被拦住 | 否 | 几秒 |
| 2 | `collect_stats.py`：从已有日志统计提问、审批、拒绝、等待时间（默认只统计 11-20 之后的运行） | 否 | 几秒 |
| 3 | **最终重跑**：Software / Newsroom / Fund（加上 `INCLASS` 的话还有 Test 9），在正常设置下各跑 2 次 | 是 | 约 1.5 小时 |
| 4 | **记忆对照**：Software 和 Fund 再跑"记忆关闭"和"预载记忆"两种条件，各 2 次 | 是 | 约 1.5 小时 |
| 5 | `judge_outputs.py`：对所有产出做盲评打分 | 是 | 约 15 分钟 |
| 6 | `make_report_assets.py`：生成报告的表格、数字和图 | 否 | 几秒 |

- 第 3 步的结果同时就是记忆对照里的 Cold 条件，所以不会重复跑。
- 中途断了（API 故障、电脑睡眠等），用同样的命令重跑即可，已完成的会自动跳过。
- 运行时的代码版本会记录在 `results/code.txt`，报告里会自动写上这个 commit。**所以一定要在最新的 main 上运行。**
- 第 2 步统计的是旧版代码的人工测试日志，在报告里作为测试过程的历史记录。最终数字以第 3 步为准。

## 编译报告

```bash
cd docs/report
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

没跑完的数字会显示成红色的 **[TBD]**，所以任何时候都能编译。跑完第 5 步后重新编译，就会自动填上。

## 跑完后需要人工补的地方（main.tex 里搜 `TODO`）

1. `Test sets` 段：确认 Test 9 就是官方的 closed final test set。如果还有其他 final 任务，要补进表 1 和第 5 节。
2. `Re-run on the final code` 段：和 12 月 7 日那次运行比较，点出失败或得分低的任务（理由在 `judge.json` 里）。
3. `Human-in-the-loop behaviour` 段：写一句结论，例如哪些 agent 在提问，这些问题是否有必要。
4. `Controlled ablation` 段：写一到两句解读，说明哪个指标有变化，变化是否超过重复实验之间的波动。
   自动生成的那句只陈述数字，不下结论。

## 对原稿的一处修正

`results.tex` 里原来写的是 "every output passing its checks"。实际上 scenario 任务在 harness 里只检查是否完成
（见 `evaluation/test_cases.py`），只有 development set 有内容检查。所以这句改成了准确的说法。
