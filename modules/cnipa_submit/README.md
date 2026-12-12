# CNIPA browser submit

此模块通过 Playwright 自动填报国家知识产权局专利业务办理系统，并将申请保存为草稿。它不尝试绕过登录、人脸、短信、滑块、电子签名或数字证书验证，也不提供无人值守正式提交/缴费路径。

## 安全行为

- 默认是 dry-run：自动填写、上传、触发页面自带格式预检、保存草稿并截图，然后停止。
- 登录实名认证/人脸/短信/滑块、费减资格与签章材料、电子签名/UKey、最终正式提交与缴费均为强制人工接管点。
- 每个人工接管点都会保存截图、写入断点状态并在终端提示；人工完成后按回车继续。
- 程序不会定位或点击最终正式提交/缴费按钮。即使传入 \`--live\`，最终操作也必须由申请人本人完成。
- 身份证件、统一社会信用代码、申请文件及浏览器用户数据目录仅保存在本地。不要把真实申请信息、浏览器配置目录或状态文件提交到 Git。

## 安装

建议 Python 3.10+。

\`\`\`powershell
python -m pip install -r requirements-cnipa-submit.txt
python -m playwright install chromium
\`\`\`

使用持久化 Edge 用户数据目录（首次运行时可由本人正常登录）：

\`\`\`powershell
python -m modules.cnipa_submit --config examples/cnipa_submission.example.json --user-data-dir "$env:LOCALAPPDATA\\CNIPA\\PlaywrightProfile" --browser-channel msedge
\`\`\`

连接已经由用户本人启动并登录的 Chrome/Edge（需要浏览器以远程调试模式启动）：

\`\`\`powershell
python -m modules.cnipa_submit --config path\\to\\submission.json --cdp-endpoint http://127.0.0.1:9222
\`\`\`

默认状态文件和截图写入 \`artifacts/cnipa_submit/\`。重启时使用相同配置、浏览器会话和 state 文件即可断点续跑。若重启后页面不在当前申请表单，先在门户中打开对应草稿，再运行恢复。

## 配置

复制示例 JSON 到本地并填写申请信息。五个文档键固定为 request、description、claims、abstract、abstract_drawing；每项必须指向存在的 .docx 文件。附图使用 png/jpg/tif/bmp/pdf 等文件，且每项必须显式声明 \`black_and_white: true\`。该标记是使用者声明，并非图像颜色分析；图纸实际格式与黑白属性仍须由申请人检查并由门户预检。

示例中的单位、人员、号码和文件路径均为占位内容，不代表真实申请数据。配置文件可能含个人信息，应仅保存在本机。

## 选择器适配

全部页面定位统一放在 \`selectors/cnipa_selectors.json\`。随仓库提供的是模拟表单映射，不应视为 CNIPA 生产系统当前 DOM 的保证。线下执行 Agent 检查门户页面后，只需更新该 JSON，不需要修改状态机代码。遇到页面结构变化或未匹配选择器时，程序应失败并保留 state，不应猜测按钮或扩大点击范围。

## 断点与恢复

状态文件以原子替换方式写入，并记录已完成阶段、逐个文件上传进度、预检文本、截图和挂起的 HITL checkpoint。重复执行会跳过已经落盘的步骤。配置文件和 state 文件必须对应同一个 submission_id；不同申请请使用不同 ID/state 路径。

## 模拟表单验收

\`\`\`powershell
python -m pip install -r requirements-cnipa-submit.txt
python -m playwright install chromium
python -m pytest
\`\`\`

测试使用本地 HTML 模拟页面，不登录真实 CNIPA 系统，不涉及真实申请、签章或缴费。
