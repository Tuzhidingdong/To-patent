# CNIPA submit workflow

该模块通过 Playwright 填写国知局申请表并保存草稿。它不绕过登录、实名认证、人脸/短信/滑块验证、电子签名/UKey，也不点击正式提交或缴费。

## 两种五书模式

配置项 \`five_doc_mode\`：

- \`ckeditor\`：\`ckeditor_content\` 提供 \`claims\`、\`description\`、\`drawings\`、\`abstract\` 四个结构化 HTML 片段；工作流依次切换 \`#tab-Claims\`、\`#tab-Description\`、\`#tab-Drawings\`、\`#tab-Abstract\`，将内容注入可见的 \`.ck-content.editor1\`。
- \`zip_upload\`：\`five_doc_zip\` 指向预先打包的 .zip，工作流通过 \`input.el-upload__input[accept=".zip"]\` 上传。

摘要附图图号通过 \`abstract_figure_number\` 写入摘要附图折叠卡片，不需要单独的 \`abstract_drawing.docx\`。若配置了附图，则必须给出正整数图号。

## DOM profile

\`selectors/cnipa_selectors.json\` 是 CI 模拟页面规则；\`selectors/cnipa_real_selectors.json\` 保存本次任务明确提供的真实 DOM 锚点。真实 profile 中尚未提供的申请人/发明人字段、费减复选框及图号输入框 CSS 以空映射标记，生产运行会失败关闭，不能把模拟选择器误当成实测生产规则。将 Exec-Agent-B 原始完整 JSON 补齐后，再将 \`_production_ready\` 设为 true。

目前已锁定的 DOM 锚点包括五个 \`.collapse-card.*\` 卡片、四个 CKEditor 页签、\`.ck-content.editor1\`、ZIP input、保存容器/确认弹窗及两类预览错误节点。

## 顺序与保存校验

申请人列表全部新增并填写后，才允许勾选费减；流程状态机也会阻止在 \`applicants_filled\` 前勾选。预览阶段收集 \`.el-message.el-message--error\` 和 \`.el-form-item__error\`；发现错误时阻止保存。保存从 \`div.fmzlqqs-btn\` 中点击“保 存”，弹窗默认选择“保存不刷新”，随后确认。预览和保存不是旧版独立预检按钮。

## 安装与测试

\`\`\`powershell
python -m pip install -r requirements.txt -r requirements-cnipa-submit.txt
python -m playwright install chromium
python -m pytest tests/test_cnipa_submit.py
\`\`\`

测试使用本地 ElementUI + CKEditor 结构模拟页面，不登录真实国知局系统。默认 dry-run 保存草稿；正式提交和缴费始终由申请人本人操作。
