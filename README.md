# 文档模板技能合集

从模板设计到既有文档套版：先明确结构、字段与填写约束，再将原文逐项映射到模板，检查信息是否遗漏。

## 技能索引

| 技能 | 导入版本 | 用途 |
| --- | --- | --- |
| [doc-template-build](skills/doc-template-build/SKILL.md) | 1.0.0 | 从写作规范、标杆样文或文档类型设计模板，定义槽位、容量与填写指引，导出槽位清单。 |
| [doc-template-refit](skills/doc-template-refit/SKILL.md) | 1.0.0 | 将既有文档按模板重排，建立信息落点台账，检查事实、条件、状态、单位与来源是否保留。 |

可以单独使用其中一个技能，也可以先用 build 制作模板，再将模板与 `slots.txt` 交给 refit。模板容量不足时，应调整结构或安排备注、附录，保留需要说清的信息。

## 使用

下载合集 ZIP，或克隆仓库：

```bash
git clone https://github.com/yamasite/doc-template-skills.git
```

按所用 Agent 的技能安装方式导入需要的完整目录。入口为 `SKILL.md`，复制时保留 `references/` 和 `scripts/`。

也可以直接让 Agent 读取入口：

```text
读取 skills/doc-template-build/SKILL.md，
根据我提供的写作规范制作开发者指南模板，交付模板、slots.txt 和填写说明。
```

有源文档和模板后，再使用 `skills/doc-template-refit/SKILL.md`，要求交付套版后的成稿、信息落点台账、未能适配清单和待确认项。

## 配套检查

在仓库根目录运行模板自检，导出供套版阶段使用的槽位清单：

```bash
python3 skills/doc-template-build/scripts/slot_lint.py template.md --emit-slots slots.txt
```

检查套版后的受保护信息与模板槽位覆盖：

```bash
python3 skills/doc-template-refit/scripts/coverage_check.py source.md output.md --slots slots.txt
```

覆盖检查脚本支持文本、Markdown、HTML 和 DOCX；读取 DOCX 需要 `python-docx`。脚本做机械比对，等价换算、语义是否保留与落点是否正确仍需人工复核。

完整的开发者指南模板示例见 [worked-example.md](skills/doc-template-build/references/worked-example.md)。

## 内容范围

合集完整保留两个导入 ZIP 中的 9 个技能文件，包含技能入口、参考资料和两个 Python 检查脚本。另附合集索引与使用说明。
