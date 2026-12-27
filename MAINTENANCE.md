# 申请季定期维护与核验指南（2027/28 及后续轮次）

当前目录含 7,764 份教师资料、10,913 条来源记录和 192 张项目或路径卡。每次更新先核对学校与学院的公开入口，再补名录和教师。优先核查临近截止、日期口径不同和年度待核的项目，详见[本轮复核记录](DATA_REVIEW.md)。

## 一键体检（建议每月运行一次，约 10 秒）

```powershell
python scripts/audit_freshness.py
```

脚本以香港日期为准，截止统计按轮次计算，同一项目可有多条记录。带时刻及仅有日期的截止均计入；当日截止列为当日待核，具体时刻仍以官网为准。未来 30 天清单包含运行当日及第 30 天。复核队列取项目关联来源中最早的核查日期，逐项回访后再更新对应来源。

1. **未来 30 天内即将截止的项目列表**：优先核对官网是否延期、新增补录轮次或更新具体截止时间。
2. **已过截止的项目统计**：进入下一个申请季（如 2028/29）前，逐批回访对应官网确认新一轮开放日期。
3. **未注明招生年度的项目（`cycleVerified: false`）**：待官网发布明确学年与日期后再补齐，绝不提前推断。
4. **重点观察单位清单**：
   - `hkust-5`（港科大筹建中的医学院 `medicine.hkust.edu.hk`）：待正式开放研究型硕博项目与师资名录后按标准流程收录。
   - `cityu-9`（港城大能源及环境学院）、`cityu-10`（港城大法律学院）及 `cityu-innovation`：目前位于 `www.cityu.edu.hk/*` 受 Incapsula 挑战限制，遵循不绕过原则保留官方入口说明，如后续开放独立无阻断子域名再行补录。
5. **核查日期最早的项目**：按时间顺序轮换复核学费、奖学金标准与英语豁免条款。

## 标准更新与发版流程

1. **修改数据来源**：在 `data/research/` 中新增或更新核验记录（保留原始 HTTP SHA-256 留痕与实际核查日期 `checkedAt`），在 `scripts/build_catalog.py` 中接入。
2. **重建与全量验证**：
   ```powershell
   python scripts/build_catalog.py
   python scripts/build_catalog.py --check
   python -m unittest discover -s tests -p "test_*.py"
   node --test tests/*.test.cjs
   ```
3. **合并与发布**：提交 PR 待 Linux + Windows 双平台 CI 全绿后合入 `main`；如需发布新一版离线包，在合入提交上推送 `v0.1.0a<序号>` 标签，GitHub Actions 将自动校验打包并上传至 GitHub Releases。
