# CNIPA submit workflow

该模块通过 Playwright 填写国知局申请表并保存草稿。它不绕过登录、实名认证、人脸/短信/滑块验证、电子签名/UKey，也不点击正式提交或缴费。

## 两种五书模式

配置项 \`five_doc_mode\`：

- \`ckeditor\`：\`ckeditor_content\` 提供 \`claims\`、\`description\`、\`drawings\`、\`abstract\` 四个结构化 HTML 片段；工作流依次切换 \`#tab-Claims\`、\`#tab-Description\`、\`#tab-Drawings\`、\`#tab-Abstract\`，将内容注入可见的 \`.ck-content.editor1\`。
- \`zip_upload\`：\`five_doc_zip\` 指向预先打包的 .zip，工作流通过 \`input.el-upload__input[accept=".zip"]\` 上传。文件上限为 200 MB，压缩包必须至少包含一个 \`.xml\` 文件；只包含 \`.docx\` 的压缩包会被拒绝。附图批次仍单独限制为 30 MB。

摘要附图图号通过 \`abstract_figure_number\` 写入摘要附图折叠卡片，不需要单独的 \`abstract_drawing.docx\`。若配置了附图，则必须给出正整数图号。 IPC 分类号是可选项：仅当配置中的 ipc_codes 非空且 selector profile 配置了 application.fields.ipc_codes 时才填写。

## DOM profile

\`selectors/cnipa_selectors.json\` 是 CI 模拟页面规则；\`selectors/cnipa_real_selectors.json\` 保存本任务已经明确提供的生产 DOM 锚点。真实站申请人/发明人表单支持由 profile 的 \`application.modal_forms.applicant/inventor.mode=modal\` 切换弹窗录入；\`applicant_fields\` / \`inventor_fields\` 可为字段配置 \`label\`（或 \`labels\`）及可选 \`type=select\`。字段优先通过同行 \`.el-form-item__label\` 定位；行内 CSS 模式仍兼容旧模拟选择器。

可直接传入 Exec-Agent-B 导出的本地脱敏 JSON，不需要提交到仓库：

\`\`\`powershell
python -m modules.cnipa_submit.cli --config filing.json --selectors "C:\cnipa\cnipa_selectors.json"
\`\`\`

\`--selectors\` 支持自定义路径；解析器兼容平铺映射，以及 \`selectors\` / \`selector_map\` / \`cnipa_selectors\` / \`data\` 包装层和常见 camelCase 字段组名。仓库内的 \`cnipa_real_selectors.json\` 仍保持 \`_production_ready=false\`，因为现场未提供发明名称/IPC、联系人及导航/草稿恢复定位；不会伪装成一份可独立上线的完整 profile。实际使用的脱敏 JSON 应在补齐这些必需字段后显式标记 \`_production_ready=true\`。

已收录的现场选择器包括费减复选框 \`.collapse-card.sqr .common-br-cell label.el-checkbox.gs-checkbox input.el-checkbox__original\`、摘要附图图号输入 \`.collapse-card.zyfy .gs-input.zyft-input input.el-input__inner\`，以及国知局自研确认框 \`.el-dialog__wrapper.new-gs-message-box.gs-dialog.gs-dialog-confirm\`。

## 顺序与保存校验

申请人列表全部新增并填写后，才允许勾选费减；流程状态机也会阻止在 \`applicants_filled\` 前勾选。预览阶段收集 \`.el-message.el-message--error\` 和 \`.el-form-item__error\`；发现错误时阻止保存。保存从 div.fmzlqqs-btn 中点击“保 存”，并通过 application.save_dialog_title 精确选择提示弹窗（默认标题“提示”）。点击“保存不刷新”后，若站点直接关闭弹窗、未配置二级确认文字，或二级确认按钮不存在，则只等待弹窗关闭，不强制点击“确定”。application.draft_saved 和 hitl.* 选择器均为可选；缺失时跳过对应状态标记/人工接管提示。联系人输入框若已直接渲染在 .collapse-card.lxr 中，可用 CSS 或 placeholder selector 直接填写，不需要配置 application.add_contact。预览和保存不是旧版独立预检按钮。

## 安装与测试

\`\`\`powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest tests/test_cnipa_submit.py
\`\`\`

测试使用本地 ElementUI + CKEditor 结构模拟页面，不登录真实国知局系统。默认 dry-run 保存草稿；正式提交和缴费始终由申请人本人操作。
