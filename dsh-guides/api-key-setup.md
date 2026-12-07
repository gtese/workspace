# 在 DeepSeek Harness 中配置 API Key

> 适用版本：DeepSeek Harness（DSH）0.2.2 及以上 · 桌面版与 Web 版操作一致
> 配置即时生效，**不需要重启**；改动在下一次请求时读取。
> 全文依据 DSH 自带文档 `docs/user/guide/providers.zh.md`，界面文案与当前版本一致。

---

## 0. 先确认你拿到的是哪种 Key

| 你手上的 Key | 来源 | 走第几章 |
| --- | --- | --- |
| `sk-` 开头、由 IT 发放，配了 `https://api.tri.local` 这类内网地址 | 公司网关（new-api 中转） | **第 1 章**（推荐） |
| 在 platform.deepseek.com 自己申请的 | DeepSeek 官方 | **第 2 章** |

两者可以同时存在，互不影响；模型选择器里会并列显示。

---

## 1. 场景 A：配置公司网关的 Key（推荐）

公司网关（new-api）是 OpenAI 兼容中转，一把 Key 可以调用网关上已开通的多个模型，费用统一在网关侧统计和对账。

### 1.1 打开设置

打开 **设置** → **模型**。

![模型页：DeepSeek 卡片与「添加模型提供商」入口](assets/providers-models-page.zh.png)

### 1.2 添加提供商

点 **添加模型提供商**，在弹出的卡片里切换到 **自定义模型 API** 选项卡。

![自定义模型 API 表单](assets/providers-custom-form.zh.png)

### 1.3 按这张表填

| 字段 | 填什么 | 说明 |
| --- | --- | --- |
| **Provider ID** | `tri-gateway` | 小写字母开头；**创建后永久不可改**，会写进会话记录和凭据引用 |
| **显示名称** | `公司网关` | 随便写，只影响界面显示 |
| **API 地址** | `https://api.tri.local/v1` | **必须带 `/v1`**，不要写成 `https://api.tri.local` |
| **API 协议** | `OpenAI Chat Completions` | 默认项就是它；选错会全部请求报错 |
| **API 密钥** | 粘贴 IT 发给你的 `sk-...` | 保存后只写不可读，界面只显示脱敏预览 |

### 1.4 添加模型

两种方式，任选：

- **自动**：点 **获取可用模型** → 弹出可搜索列表 → 勾选需要的模型 → **更新列表**。
- **手动**：点 **添加模型**，直接填模型 ID。ID 必须和网关 `/v1/models` 返回的完全一致，常见写法如
  `deepseek-v4.1-flash-1017`、`qwen3.8-max`、`kimi-k3.1-pro`（**以网关实际返回为准**，写错会报 `UNKNOWN_MODEL` 或 404）。

> 探测失败或列表为空**不影响使用**，手填效果完全一样。网关若不开放 `/v1/models`，就只能手填。

### 1.5 创建并选择模型

点 **创建提供商** → 回到对话页 → 在底部模型选择器里选中刚配的模型即可。

---

## 2. 场景 B：配置 DeepSeek 官方 Key

1. **设置 → 模型** → 找到 **DeepSeek** 卡片；
2. 在 **API 密钥** 里粘贴 `sk-...`，点 **保存**；
3. 完毕。使用默认端点时，模型列表会**自动跟随 DeepSeek 官方发布的列表**（首次加载，之后约每 10 分钟后台刷新），不用手工维护；
4. 模型选择器里出现 `deepseek-flash` / `deepseek-v4-pro` 等即成功。

> 只有想用自定义模型清单时，才去 **自定义设置 → 模型目录** 编辑；点 **恢复默认模型** 会重新跟随官方列表（并清掉你对整个目录的改动）。

---

## 3. 场景 C：用环境变量注入 Key（不落盘）

适合批量分发、容器部署，或不想把 Key 存进配置文件：

```bash
# DeepSeek 官方路由默认读这个变量
export DEEPSEEK_API_KEY="sk-..."
```

自定义网关则在配置文件里声明变量名，Key 就不会写进 DSH 的凭据库：

```yaml
# $DSH_HOME/profiles/<profile>/cordis.patch.yml
- id: llm-pi-ai
  config:
    providers:
      tri-gateway:
        api: openai-completions
        baseURL: https://api.tri.local/v1
        apiKeyEnv: TRI_GATEWAY_KEY      # 从这里读，而不是保存到 .credentials.yaml
        models:
          - id: deepseek-v4.1-flash-1017
```

```bash
export TRI_GATEWAY_KEY="sk-..."
```

表单里 **API 密钥留空** 时也会走环境认证：字段下方的提示会告诉你是否检测到变量（绿色=已检测到，黄色=没找到，灰色=读取失败）。**检测只查变量存在与否，不验证 Key 是否有效。**

---

## 4. 怎么确认配好了

| 检查项 | 通过的样子 |
| --- | --- |
| 模型选择器 | 能看到刚添加的模型（看不到 = 模型目录为空或 Provider 未保存） |
| 发一句话 | 有正常回复，不是报错卡片 |
| 网关后台 | new-api 控制台的日志里能看到你这条调用（顺便能核对额度） |
| 换个模型 | 同 Provider 下其他模型也能选（说明凭据复用了） |

---

## 5. 常见报错对照

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `MISSING_CREDENTIAL` | 没填 Key，或引用的环境变量不存在 | 在模型页保存 Key，或 `export` 对应变量 |
| `UNKNOWN_MODEL` | 选中的模型不在目录里 | 选已配置模型，或给该 Provider 补上模型 ID |
| **获取可用模型** 返回 401 | Key 错误/过期 | 核对 Key；仍不行就手填模型 ID |
| 探测提示「既没有 data 数组也没有 models 对象」 | 端点返回格式不标准 | 手填模型 ID |
| Key 和地址都对，但**每个请求**都被拒 | 网关的请求形状和 OpenAI 不同 | 在路由上加 `compat.supportsDeveloperRole: false` 与 `compat.maxTokensField: max_tokens` |
| 只有推理模型失败 | 系统提示词以 `developer` 角色发出，网关不认 | 同上，设 `compat.supportsDeveloperRole: false` |
| DeepSeek 模型选 `off` 仍在思考 | 空 `off` 不发送任何字段 | 加 `compat.thinkingFormat: deepseek` |
| 连接报证书错误 | 内网 `*.tri.local` 证书不被信任 | 安装公司根证书（`tri-ca`），或让 IT 签发公信证书 |
| 图片发不出去 | 模型未声明图片能力 | 自定义模型加 `input: [text, image]` |

> `compat.*` 这些开关在设置页没有表单字段，需要编辑 `$DSH_HOME/profiles/<profile>/cordis.patch.yml`，保存后下一次请求生效。

---

## 6. 安全规则（请务必遵守）

1. **一人一把 Key**，不要互相转借——网关按 Key 统计用量和对账。
2. Key 只存在两个地方：DSH 的 `$DSH_HOME/.credentials.yaml`，或环境变量。**不要**写进脚本、文档、Git 仓库、聊天记录。
3. 界面上已保存的 Key **不可读、不可复制**，这是设计如此；需要更换时直接在输入框粘贴新 Key 覆盖。
4. 要删除已保存的 Key：把输入框内容清空（Backspace/Delete）→ **保存**，即可删除存储的 Key 并回退到环境认证。
5. Key 疑似泄露：**立刻**去网关后台禁用该 Key 并重新签发，不要只改本地配置。
6. 不要把 `$DSH_HOME/profiles/*/cordis.patch.yml` 直接提交到公共仓库——如果里面写了明文 Key，请改用 `apiKeyEnv`。

---

## 7. 附录：配置到底写在哪

| 内容 | 位置 |
| --- | --- |
| Provider / 模型 / 协议 / 地址 | `$DSH_HOME/profiles/<profile>/cordis.patch.yml`（设置页顶部的**打开配置文件**可直接编辑） |
| API 密钥 | `$DSH_HOME/.credentials.yaml`（设置里只保留凭据引用） |
| 生效时机 | 下一次请求；无需重启 DSH |
| profile 名 | 桌面版为 `desktop`，`dsh web` 启动为 `web` |

想手工核对配置，可以执行：

```bash
grep -A6 "llm-pi-ai" "$DSH_HOME/profiles/desktop/cordis.patch.yml"
```

看到 `providers: {}` 说明还没配任何自定义提供商；配好后这里会出现你填的 Provider ID。

---

## 8. 一页速查

```
设置 → 模型 → 添加模型提供商 → 自定义模型 API
  Provider ID : tri-gateway
  显示名称     : 公司网关
  API 地址     : https://api.tri.local/v1
  API 协议     : OpenAI Chat Completions
  API 密钥     : sk-****（IT 发放）
  模型        : 获取可用模型 / 手动添加 → 创建提供商
```

有问题先看第 5 章报错对照；仍不通，把 **Provider ID、API 地址、协议、报错原文**（**不要带 Key**）发给 IT。
