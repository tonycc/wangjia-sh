# 仓库指南

## 项目结构与模块组织

本仓库目前主要包含 AI 装修渲染平台的产品文档和静态 HTML 原型。

- `agent.md` 定义后续 agent 执行开发任务时必须遵守的工作约定。
- `docs/superpowers/specs/` 存放需求、产品设计、技术架构等规格文档。
- `docs/superpowers/plans/` 存放 MVP 实施计划，后续开发必须以该计划为准。
- `docs/product/prototypes/` 存放产品原型说明文档。
- `docs/product/prototypes/html/` 存放可运行的静态原型，包括 `index.html`、`styles.css` 和 `app.js`。

新增文档应放在相关规格、计划或原型目录下。除非实施计划明确要求，不要提前新增应用源码目录。

## 构建、测试与本地开发命令

当前仓库尚未配置包管理器、构建系统或自动化测试框架。HTML 原型使用原生 HTML/CSS/JavaScript。

- 直接用浏览器打开 `docs/product/prototypes/html/index.html`，查看静态原型。
- 如需本地静态服务，可运行：

```sh
python3 -m http.server 8000 --directory docs/product/prototypes/html
```

除非后续构建流程明确规定，不要提交生成产物或编译输出。

## 编码风格与命名约定

Markdown 文档应使用清晰标题、短段落和相对链接。现有项目文档以中文为主；除非任务另有要求，应匹配周边文档语言。

静态原型中的 HTML/CSS/JS 使用两个空格缩进。HTML 优先使用语义化标签；CSS 类名应描述用途，例如 `phone-screen`、`admin-panel`、`primary-action`。JavaScript 使用 `const`、小函数和 `data-*` 属性管理视图切换。

## 测试指南

当前没有自动化测试。修改文档后，应手动检查标题层级和相对链接。修改原型后，应打开 HTML 原型并验证顶部视图切换、小程序流程步骤和管理端导航是否正常。

后续如果加入自动化测试，请在本文件补充测试命令，并将测试文件放在靠近被测源码的位置。

## 提交与 Pull Request 规范

当前目录不是 Git 仓库，无法从历史记录推断本项目专属提交规范。提交信息建议使用简短祈使句，例如 `Add prototype field matrix` 或 `Update MVP implementation plan`。

Pull Request 应包含变更摘要、影响路径、已执行的验证步骤。涉及原型界面变更时，应附截图或录屏；涉及计划或规格变更时，应链接相关文档章节。

## Agent 专用说明

开始实现任务前，必须先阅读 `agent.md`，并遵循 `docs/superpowers/plans/2026-05-02-ai-interior-platform-mvp-implementation-plan.md`。不要跳过计划步骤、擅自扩大范围、手工修改生成的 API client，或提交任何密钥与敏感信息。
