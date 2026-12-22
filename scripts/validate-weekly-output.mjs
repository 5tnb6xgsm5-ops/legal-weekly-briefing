#!/usr/bin/env node
/**
 * validate-weekly-output.mjs
 *
 * legal-weekly-briefing 输出校验脚本（周报 Markdown 硬规则校验器）
 *
 * 只查硬规则，不查软质量。精选区（AI+法律/纯法律）和雷达区规则不同：
 *
 * 精选区 P0 阻塞：缺摘要段 / 缺推荐理由（💡 行）
 * 精选区 P2 提示：缺信号级别标注（📡 行）
 * 雷达区 P2 提示：缺来源标注（📂 行）
 *
 * 全局规则：
 * - P0 阻塞：精选条目数 ≠ 12（AI+法律 5 + 纯法律 7）；AI+法律 ≠ 5 / 纯法律 ≠ 7
 * - P1 警告：雷达区 >8
 * - P2 提示：条目缺 URL（🔗 行）
 * - P1 警告：摘要疑似截断（<30 字或以「年」「月」结尾）
 *
 * 用法：
 *   node scripts/validate-weekly-output.mjs <周报.md>
 *   node scripts/validate-weekly-output.mjs <周报.md> --strict  # WARN 也视为失败
 */

import { readFileSync } from 'node:fs';

if (process.argv.includes('-h') || process.argv.includes('--help')) {
  console.log('Usage: node scripts/validate-weekly-output.mjs <周报.md> [--strict]');
  process.exit(0);
}

const file = process.argv[2];
const strict = process.argv.includes('--strict');

if (!file) {
  console.error('Usage: node scripts/validate-weekly-output.mjs <周报.md> [--strict]');
  process.exit(2);
}

const content = readFileSync(file, 'utf-8');
const errors = [];   // P0 阻塞
const warnings = []; // P1/P2 警告

// ========== Demo 模式检测 ==========
// 演示周报（标题含 Demo）使用预置示范数据，无【评分】标注、条数为 10（3 AI + 7 纯法律），
// 不适用「12 条精选」硬规则——只做字段完整性检查。
const isDemo = /^#\s*法律周报\s*Demo/.test(content) || content.includes('演示周报');

// ========== 解析三板块 ==========
// 板块标题：## AI + 法律 / ## 纯法律 / ## 其他领域速览（雷达区）
// 条目标题：### 【评分】标题
// 条目内容：标题行之后到下一个 ### 或 ## 或文件末尾

const lines = content.split('\n');

const sectionPatterns = {
  aiLegal: /##\s*AI\s*\+\s*法律/,
  pureLegal: /##\s*纯法律/,
  radar: /##\s*其他领域速览/,
};

const entryPattern = /^###\s*【[\d.]+】/;
const demoEntryPattern = /^###\s*\S/; // demo 周报条目无【评分】标注

// 解析条目：每个条目是一个 block（标题行 + 后续内容行）
const entries = []; // { section, title, body[], lineNumber }
let currentSection = null;
let currentEntry = null;

for (let i = 0; i < lines.length; i++) {
  const line = lines[i];

  if (sectionPatterns.aiLegal.test(line)) { currentSection = 'aiLegal'; continue; }
  if (sectionPatterns.pureLegal.test(line)) { currentSection = 'pureLegal'; continue; }
  if (sectionPatterns.radar.test(line)) { currentSection = 'radar'; continue; }

  if (isDemo && demoEntryPattern.test(line) && !entryPattern.test(line)) {
    if (currentEntry) entries.push(currentEntry);
    currentEntry = { section: currentSection, title: line.trim(), body: [], lineNumber: i + 1 };
    continue;
  }

  if (entryPattern.test(line)) {
    if (currentEntry) entries.push(currentEntry);
    currentEntry = { section: currentSection, title: line.trim(), body: [], lineNumber: i + 1 };
    continue;
  }

  if (currentEntry && !line.startsWith('## ')) {
    currentEntry.body.push(line);
  }
}
if (currentEntry) entries.push(currentEntry);

// 按板块统计
const aiEntries = entries.filter(e => e.section === 'aiLegal');
const pureEntries = entries.filter(e => e.section === 'pureLegal');
const radarEntries = entries.filter(e => e.section === 'radar');
const totalCount = aiEntries.length + pureEntries.length;

// ========== P0 · 周报精选条目数 = 12（AI+法律 5 + 纯法律 7，demo 模式豁免） ==========
if (!isDemo && totalCount !== 12) {
  errors.push(
    `周报精选条目数 = ${totalCount}，预期 12（AI+法律 5 + 纯法律 7）。\n` +
    `  → 修复：检查评分排序结果，确认精选条目数量\n` +
    `  → 规则：SKILL.md 第一性原理·Tier 1 精读区`
  );
}

// ========== P0 · 精选区条目必须有摘要段（雷达区豁免） ==========
// 摘要 = 标题行之后第一个非空、非 📡/💡/🔗/📂/--- 标记、非 URL 的内容行
const isAbstractLine = (l) => {
  const t = l.trim();
  return t.length > 0
    && !t.startsWith('📡') && !t.startsWith('💡') && !t.startsWith('🔗') && !t.startsWith('📂')
    && t !== '---' && !/^https?:\/\//.test(t);
};
for (const entry of entries) {
  if (entry.section === 'radar') continue; // 雷达区无摘要，豁免
  const abstractLine = entry.body.find(isAbstractLine);
  if (!abstractLine || abstractLine.trim().length < 10) {
    errors.push(
      `Line ${entry.lineNumber}: 条目「${entry.title.slice(0, 50)}...」缺摘要段或摘要过短。\n` +
      `  → 修复：确认 candidates.jsonl 中 abstract 字段非空且渲染到 MD\n` +
      `  → 规则：全局禁令·候选数据 / curation-guide.md·摘要三级回退`
    );
  }
}

// ========== P0 · 精选区条目必须有推荐理由（💡 行，雷达区/demo 豁免） ==========
for (const entry of entries) {
  if (entry.section === 'radar' || isDemo) continue; // 雷达区无推荐理由；demo 用示范数据
  const hasRecommend = entry.body.some(l => l.trim().startsWith('💡'));
  if (!hasRecommend) {
    errors.push(
      `Line ${entry.lineNumber}: 条目「${entry.title.slice(0, 50)}...」缺推荐理由（💡 行）。\n` +
      `  → 修复：确认 candidates.jsonl 中 recommend 字段非空且渲染到 MD\n` +
      `  → 规则：全局禁令·候选数据 / curation-guide.md·recommend 缺失纪律`
    );
  }
}

// ========== P1 · 精选区摘要疑似截断 ==========
for (const entry of entries) {
  if (entry.section === 'radar') continue;
  const abstractLine = entry.body.find(isAbstractLine);
  if (abstractLine) {
    const t = abstractLine.trim();
    if (t.length < 30 || /[年月]$/.test(t)) {
      warnings.push(
        `Line ${entry.lineNumber}: 条目「${entry.title.slice(0, 50)}...」摘要疑似截断（${t.length}字，以「${t.slice(-3)}」结尾）。\n` +
        `  → 建议：检查 abstract 字段是否被截断，必要时 WebFetch 取正文前 200 字\n` +
        `  → 规则：curation-guide.md·摘要三级回退`
      );
    }
  }
}

// ========== P0 · AI+法律板块条目数 = 5（demo 豁免） ==========
if (!isDemo && aiEntries.length !== 5) {
  errors.push(
    `AI+法律板块条目数 = ${aiEntries.length}，预期 5（3 国外 + 2 国内）。\n` +
    `  → 建议：检查 Phase 2.5 AI+法律动态补充是否完成\n` +
    `  → 规则：SKILL.md Phase 2.5·国内外双源`
  );
}

// ========== P0 · 纯法律板块条目数 = 7（demo 豁免） ==========
if (!isDemo && pureEntries.length !== 7) {
  errors.push(
    `纯法律板块条目数 = ${pureEntries.length}，预期 7。\n` +
    `  → 建议：检查评分排序结果\n` +
    `  → 规则：SKILL.md 第一性原理·Tier 1 精读区`
  );
}

// ========== P1 · 雷达区条目数 ≤8 ==========
if (radarEntries.length > 8) {
  warnings.push(
    `雷达区（其他领域速览）条目数 = ${radarEntries.length}，预期 ≤8。\n` +
    `  → 建议：检查 radar_score_ceiling 配置\n` +
    `  → 规则：SKILL.md 第一性原理·Tier 2 雷达区`
  );
}

// ========== P2 · 条目缺 URL（🔗 行） ==========
for (const entry of entries) {
  const hasUrl = entry.body.some(l => l.trim().startsWith('🔗') || /https?:\/\//.test(l));
  if (!hasUrl) {
    warnings.push(
      `Line ${entry.lineNumber}: 条目「${entry.title.slice(0, 50)}...」缺 URL（🔗 行）。\n` +
      `  → 建议：确认候选数据 url 字段非空\n` +
      `  → 规则：candidates-schema.md 字段契约`
    );
  }
}

// ========== P2 · AI 板块条目缺信号级别标注（📡 行，仅 AI+法律板块，demo 豁免） ==========
for (const entry of entries) {
  if (entry.section !== 'aiLegal' || isDemo) continue; // 仅 AI 板块渲染 📡 行（signal_strength 三档）
  const hasSignal = entry.body.some(l => l.trim().startsWith('📡'));
  if (!hasSignal) {
    warnings.push(
      `Line ${entry.lineNumber}: AI 板块条目「${entry.title.slice(0, 50)}...」缺信号级别标注（📡 行）。\n` +
      `  → 建议：确认 features.signal_strength 字段存在（1=格局级/2=应用落地级/3=融资动态级）\n` +
      `  → 规则：run_pipeline.py signal_labels 映射`
    );
  }
}

// ========== P2 · 纯法律板块条目缺来源+领域标签（📂 行，demo 豁免） ==========
for (const entry of entries) {
  if (entry.section !== 'pureLegal' || isDemo) continue;
  const hasSource = entry.body.some(l => l.trim().startsWith('📂'));
  if (!hasSource) {
    warnings.push(
      `Line ${entry.lineNumber}: 纯法律板块条目「${entry.title.slice(0, 50)}...」缺来源+领域标签（📂 行）。\n` +
      `  → 建议：确认 classify_source / _classify 分类器正常返回\n` +
      `  → 规则：run_pipeline.py 纯法律板块渲染逻辑（📂 来源 · 领域）`
    );
  }
}

// ========== P2 · 雷达区条目缺来源标注（📂 行，demo 豁免） ==========
for (const entry of entries) {
  if (entry.section !== 'radar' || isDemo) continue;
  const hasSource = entry.body.some(l => l.trim().startsWith('📂'));
  if (!hasSource) {
    warnings.push(
      `Line ${entry.lineNumber}: 雷达区条目「${entry.title.slice(0, 50)}...」缺来源标注（📂 行）。\n` +
      `  → 建议：确认渲染模板含来源字段\n` +
      `  → 规则：SKILL.md 周报交付格式`
    );
  }
}

// ========== 输出结果 ==========
console.log(`\n📋 legal-weekly-briefing 校验报告：${file}\n`);
if (isDemo) {
  console.log('ℹ️  Demo 模式：演示周报使用预置示范数据，豁免「12 条精选」及板块标注硬规则。\n');
}
console.log(`板块统计：AI+法律 ${aiEntries.length} 条 / 纯法律 ${pureEntries.length} 条 / 雷达区 ${radarEntries.length} 条\n`);

if (errors.length === 0 && warnings.length === 0) {
  console.log('✅ PASS · 所有硬规则通过\n');
  process.exit(0);
}

if (errors.length > 0) {
  console.log(`❌ FAIL · ${errors.length} 个 P0 阻塞项（必须修复后才能交付）\n`);
  errors.forEach((err, i) => console.log(`${i + 1}. ${err}\n`));
}

if (warnings.length > 0) {
  console.log(`⚠️  WARN · ${warnings.length} 个警告项（建议修复，不阻塞交付）\n`);
  warnings.forEach((warn, i) => console.log(`${i + 1}. ${warn}\n`));
}

if (errors.length > 0 || (strict && warnings.length > 0)) {
  console.log('🚫 校验失败，请修复上述问题后重新交付。\n');
  process.exit(1);
} else {
  console.log('✅ PASS（含警告）· 可交付，但建议修复警告项。\n');
  process.exit(0);
}
