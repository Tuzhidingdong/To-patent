# CNIPA submit workflow

该模块通过 Playwright 填写国知局申请表并保存草稿。它不绕过登录、实名认证、人脸/短信/滑块验证、电子签名/UKey，也不点击正式提交或缴费。

## 真实页面导航与超时

CLI 默认超时为 20 秒，可通过 `--timeout-ms 30000` 覆盖，也可设置环境变量 `CNIPA_SUBMIT_TIMEOUT_MS=30000`。显式命令行参数优先于环境变量。

如果现场页面必须从“未提交业务”列表页建立新案卷，应在本地 selector profile 中配置：

```json
{
  "application": {
    "list_entry": "<未提交业务列表容器 CSS>",
    "new_application_from_list": "<列表中的新申请办理入口 CSS>",
    "application_number": "input[name='dianzisqajbh']"
  }
}
```

当这两个入口选择器均存在时，工作流优先从列表页进入；否则才回退到 `application.new_application`。不会自行伪造或写入案卷号。

## 两种五书模式

配置项 `five_doc_mode`：

- `ckeditor`：`ckeditor_content` 提供 `claims`、`description`、`drawings`、`abstract` 四个结构化 HTML 片段；工作流依次切换五书页签，并等待目标 `.ck-content.editor1:visible` 真正可见后再注入内容。
- `zip_upload`：`five_doc_zip` 指向预先打包的 .zip，工作流通过 `input.el-upload__input[accept=".zip"]` 上传。文件上限为 200 MB，压缩包必须至少包含一个 `.xml` 文件；只包含 `.docx` 的压缩包会被拒绝。附图批次仍单独限制为 30 MB。

摘要附图图号通过 `abstract_figure_number` 写入摘要附图折叠卡片，不需要单独的 `abstract_drawing.docx`。若配置了附图，则必须给出正整数图号。IPC 分类号是可选项：仅当配置中的 `ipc_codes` 非空且 selector profile 配置了 `application.fields.ipc_codes` 时才填写。

## 申请人 / 发明人弹窗

工作流内置真实站常见标签默认映射，覆盖申请人名称、英文名、申请人类型、国籍/注册国家（地区）、证件类型与号码、经常居所地、省/市、街道门牌、邮政编码、电子邮箱、电话，以及发明人姓名、英文名、国籍/地区、证件类型与证件号。若现场标签有差异，可用 `applicant_fields` / `inventor_fields` 的 `labels`、`label`、`type=select` 或 CSS selector 覆盖默认映射。

## 保存与预览顺序

默认先保存草稿，再点击“预览”（`application.preview_before_save=false`）。保存支持两种真实站表现：标题为“提示”的弹窗中选择“保存不刷新”，或没有弹窗时捕获成功 Toast / 在短轮询窗口内未出现错误提示。二次“确定”按钮是可选项。

若现场 profile 显式设置 `application.preview_before_save=true`，预览后如路由跳到 `/gjsq/yulan`，工作流先截图，再优先点击 `application.preview_return`，否则使用浏览器历史返回，并等待 `footer.pt-footer` 重新可见后才继续保存。保存栏默认锚定 `footer.pt-footer`，与五书编辑器工具栏 `div.fmzlqqs-btn` 区分。

截图优先使用 Playwright 的短超时视口截图；失败时自动使用 CDP `Page.captureScreenshot` 兜底。

## 安装与测试

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest core/ tests/ -m "not network"
```

测试使用本地 ElementUI + CKEditor 结构模拟页面，不登录真实国知局系统。默认 dry-run 保存草稿；正式提交和缴费始终由申请人本人操作。仓库内 `cnipa_real_selectors.json` 保持 `_production_ready=false`，现场列表页入口和其他未知 CSS 锚点必须由实测 selector profile 补齐，不会伪装成一份完整上线 profile。
