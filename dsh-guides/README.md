# DSH 使用指南

面向同事的操作文档。

| 文件 | 说明 |
| --- | --- |
| [api-key-setup.md](api-key-setup.md) | Markdown 源文件（改内容改这个） |
| [api-key-setup.pdf](api-key-setup.pdf) | 可直接分发的 PDF（8 页） |
| [api-key-setup.docx](api-key-setup.docx) | 需要二次编辑时用 |
| [assets/](assets) | 界面截图（取自 DSH 自带文档，版本 0.2.2-rc.5） |

## 内容范围

1. 场景 A：配置公司网关（`https://api.tri.local/v1`，OpenAI 兼容）的 Key
2. 场景 B：配置 DeepSeek 官方 Key
3. 场景 C：用环境变量注入（不落盘）
4. 验证清单、常见报错对照、安全规则、配置落盘位置

## 重新生成 PDF

改完 Markdown 后：

```bash
"$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" build_docx.py api-key-setup.md
```

再把 `api-key-setup.docx` 用 Office 转换工具导出 PDF，覆盖同名文件即可。

## 事实来源

- `docs/user/guide/providers.zh.md`（DSH 0.2.2-rc.5 自带文档）
- `packages/llm/dsh-llm-deepseek-api-key/README.zh.md`（DeepSeek 官方路由的 `apiKeyEnv` 默认 `DEEPSEEK_API_KEY`）
- 实测：`https://api.tri.local/v1` 为 OpenAI 兼容端点（`/v1/models` 未带 Key 返回 401，`/api/status` 正常），证书由内网 `Enterprise Root CA` 签发
