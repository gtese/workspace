# UCloud UAPI 使用指南

本目录是 UCloud 开放 API（UAPI）的最小可用工具集：一个自带签名实现的命令行工具 `uapi.py`，加上这份说明。
适合「刚拿到 AccessKey，想搞清楚怎么调 API」的场景。

---

## 0. 先搞清楚三个入口

拿到 AccessKey ID / Secret 之后，UCloud 侧有三个地方会用到它，别搞混：

| 入口 | 地址 | 干什么 |
| --- | --- | --- |
| 密钥管理 | <https://console.ucloud.cn/uaccount/api_manage> | 创建/轮换 AccessKey，给子账号建密钥，配置访问 IP 白名单 |
| UAPI 浏览器 | <https://console.ucloud.cn/uapi/ucloudapi> | 在线选 Action、填参数、点「发送」，自动算签名并生成 cURL / SDK 示例代码。**最省事的调试入口** |
| API 文档 | <https://docs.ucloud.cn/api> | 每个 Action 的参数、必填项、返回字段 |

调用地址：

- 国内站：`https://api.ucloud.cn/`
- 海外站：`https://api.ucloud-global.com`
- 方法：`GET` / `POST` 都支持；`application/x-www-form-urlencoded` 和 `application/json` 都支持。

---

## 1. 请求的通用结构

每个请求 = `Action`（要干什么）+ 业务参数 + 认证三元组（`PublicKey`、`Signature`）。

```json
{
  "Action":    "DescribeUHostInstance",
  "Region":    "cn-bj2",
  "Limit":     10,
  "PublicKey": "<AccessKey ID>",
  "Signature": "<按下方算法算出的 40 位十六进制>"
}
```

通用参数（按需携带）：

| 参数 | 说明 |
| --- | --- |
| `Region` | 地域，如 `cn-bj2`、`hk`。绝大多数资源类 API 必填，填错会返回 `RetCode=230 Params [Region] not available` |
| `Zone` | 可用区，如 `cn-bj2-02`，创建类 API 常需要 |
| `ProjectId` | 项目 ID，不填走默认项目；**子账号必须填** |
| `Limit` / `Offset` | 分页，`Describe*` 类普遍支持，默认 `Limit=20` 左右，取全量要自己翻页 |

---

## 2. 签名算法（自己实现时唯一容易踩坑的地方）

三步，没有任何加密库依赖：

1. 把**除 `Signature` 以外**的全部参数按参数名 ASCII 升序排列；
2. 依次拼接「参数名 + 参数值」（不做 URL 编码、不加分隔符），末尾再拼上 AccessKey Secret；
3. 对整串做 **SHA1**，取小写十六进制，就是 `Signature`。

```
ActionDescribeUHostInstanceLimit10PublicKey<AccessKeyID>Regioncn-bj2<AccessKeySecret>
```

```python
import hashlib

def sign(params: dict, secret: str) -> str:
    items = sorted((k, str(v)) for k, v in params.items() if k != "Signature")
    raw = "".join(k + v for k, v in items)
    return hashlib.sha1((raw + secret).encode("utf-8")).hexdigest()
```

注意点：

- 布尔值写成 `true` / `false`；
- 浮点数整数部分为 0 时省略小数（`42.0` → `42`），且不能用科学计数法；
- 数组参数（如 `UHostIds.0`）按展开后的键名参与排序；
- 签名用的是**原始值**，不是 URL 编码后的值；
- 签名错了返回 `RetCode=171`，缺签名是 `170`。

## 3. 响应格式

所有接口统一返回：

```json
{ "Action": "DescribeUHostInstanceResponse", "RetCode": 0, "TotalCount": 2, "UHostSet": [...] }
```

`RetCode == 0` 才算成功；非 0 时看 `Message`。常见错误码：

| RetCode | 含义 | 处理 |
| --- | --- | --- |
| 110 | 响应超时（60s） | 重试或减小 `Limit` |
| 130 / 150 | 网关或后端异常 | 退避重试 |
| 153 | 被限流 | 降低并发，指数退避 |
| 161 | Action 不存在 | 拼写错误，或该产品在海外站不提供 |
| 171 | 签名错误 | 检查排序、是否混入 URL 编码、Secret 是否带空格 |
| 172 | 用户不存在 | AccessKey ID 不对/已删除 |
| 230 | Region 不可用 | 用 `GetRegion` 查真实地域名 |
| 292 | 项目不存在 | `GetProjectList` 查 ProjectId |
| 294 | 访问 IP 被拒绝 | 控制台密钥的 IP 白名单 |
| 299 | IAM 权限校验未通过 | 子账号缺策略 |

---

## 4. 常用 Action 速查

| 场景 | Action | 关键参数 |
| --- | --- | --- |
| 地域 / 可用区 | `GetRegion` | 无 |
| 项目列表 | `GetProjectList` | 无 |
| 账户余额 | `GetBalance` | 无 |
| 云主机列表 | `DescribeUHostInstance` | `Region`、`Limit`、`Offset`、`UHostIds.0` |
| 开机 / 关机 / 重启 | `StartUHostInstance` / `StopUHostInstance` / `RebootUHostInstance` | `Region` + `UHostId` |
| 重置密码 / 重装 | `ResetUHostInstancePassword` / `ReinstallUHostInstance` | `Region` + `UHostId` |
| 创建主机 | `CreateUHostInstance` | `Region`、`Zone`、`ImageId`、`LoginMode`、`Password`、`CPU`、`Memory`、`DiskSpace` |
| 镜像列表 | `DescribeImage` | `Region`、`ImageType`、`OsType` |
| 弹性 IP | `DescribeEIP` / `AllocateEIP` / `BindEIP` | `Region`、`EIPId`、`ResourceId` |
| 防火墙 | `DescribeFirewall` / `CreateFirewall` | `Region`、`FWId`、`Rule.#.Port` |
| 负载均衡 | `DescribeULB` / `DescribeVServer` | `Region`、`ULBId` |
| 云硬盘 | `DescribeUDisk` / `AttachUDisk` | `Region`、`UDiskId`、`UHostId`（部分接口还要 `az_group`） |
| 监控 | `GetMetric` | `Region`、`ResourceId`、`MetricName`、`StartTime`、`EndTime` |
| 账单 | `DescribeBillSummary` / `DescribeBillDetail` | `BillPeriod` = 当月 1 号 00:00 的 10 位时间戳；无账单数据时返回 `28087` |

> 写操作（`Create*` / `Delete*` / `Terminate*` / `Stop*` / `Reset*` …）会真实改资源、可能计费，先在 UAPI 浏览器里用只读接口确认参数，再执行。
>
> 表内 Action 均已在本账号实测存在；UCloud 部分产品（UFile、PathX、CDN、DNS、US3）走独立域名/独立签名，不在 `api.ucloud.cn` 这套指令式接口里。

---

## 4.5 模型服务平台（UAI-ModelVerse / AstraFlow 星图）账单怎么查

**计费口径**（[官方价目表](https://github.com/UCloudDoc-Team/modelverse/blob/master/price.md)）：

| 模块 | 计费方式 | 说明 |
| --- | --- | --- |
| 大模型 API 调用 | 按量后付费 | 按 token 计费；有 50 万 tokens 免费额度（2025-03-31 起正式收费）；**费用按请求结束时间归入小时账单，每小时结算一次** |
| 生图 / 视频 / 语音 | 按量后付费 | 按张、按秒、按万字符计价 |
| 模型微调 | 按量后付费 | 按训练时长（分钟级） |
| 服务管理（自部署） | 预付费 | 按算力单元 × 副本数 |

**账单在哪（重要，别查错地方）**：ModelVerse 消费**不进入** UCloud 云账单——用 `DescribeBillDetail` 查它只会得到 0。
它走的是独立订单体系，必须用 ModelVerse 专用接口：

| 目的 | Action |
| --- | --- |
| 已付订单明细（= 账单） | `ListPaidOrders`（每 key × 模型 × SKU × 小时 一笔） |
| 欠费 / 可用额 | `ListUnpaidOrders`、`GetOrderAmount` |
| 请求级 token 用量 | `ListUMInferRequestLogs`（含 cache 命中/写入 token） |
| 地域与 Key | `ListUMInferRegions`、`ListUMInferAPIKeyV2` |

完整实现与报表见 **`../modelverse-bill/`**（含订单+日志拉取、对账与 Excel 报告）。
接口文档：<https://astraflow.ucloud.cn/reference/modelverse>（页面加 `.md` 可读 Markdown）。

本目录的 `modelverse-bill.py` 查的是 **UCloud 云账单**，用来确认「云资源侧」有没有模型服务费用（结论：没有），不要拿它当 ModelVerse 账单。

**三个实测坑**：

1. `BillPeriod` 必须是**账期首日 00:00 的秒级时间戳**，传 `2026-11` 会报 `230 Params [BillPeriod] not available`；`BillingCycle`（YYYY-MM）在 `DescribeBillDetail` 上反而不认。
2. 明细里的 `ItemDetails[].ProductName` 是 `${product_id_100105}` 这种**未翻译的占位符**，别拿它做产品过滤，用 `ResourceType`。
3. `GetBillDataFileUrl`（整月账单文件下载）当前对新账号返回 `28060 parameter value error`，先用 `DescribeBillDetail` 翻页拿数。

## 5. 本目录的 `uapi.py`

不需要装任何第三方包（标准库 `urllib` + `hashlib`）。

**凭据来源**（二选一，推荐第一种）：

```bash
export UCLOUD_PUBLIC_KEY=...      # AccessKey ID
export UCLOUD_PRIVATE_KEY=...     # AccessKey Secret
```

或写入 `~/.mm/ucloud`（`chmod 600`，两行 `KEY=VALUE`）：

```
UCLOUD_PUBLIC_KEY=...
UCLOUD_PRIVATE_KEY=...
```

**用法**：

```bash
./uapi.py regions                       # 27 个地域 / 34 个可用区
./uapi.py projects                      # 项目 ID
./uapi.py balance                       # 余额
./uapi.py hosts --region cn-bj2         # 云主机
./uapi.py inv                           # 跨地域盘点主机/EIP/ULB/云盘/数据库/K8s
./uapi.py call GetRegion                # 调用任意 Action，输出原始 JSON
./uapi.py call DescribeUHostInstance --region cn-bj2 --param Limit=5 --param Offset=0
```

写操作会被拦一道，必须显式加 `--yes`：

```bash
./uapi.py call StopUHostInstance --region cn-bj2 --param UHostId=uhost-xxxx --yes
```

---

## 6. 官方 SDK / CLI（要长期跑就换这些）

- **Python SDK**：`pip install ucloud-sdk-python3`，仓库 <https://github.com/ucloud/ucloud-sdk-python3>，自带签名、重试、超时。
- **官方 CLI**：<https://github.com/ucloud/ucloud-cli>，安装见 <https://docs.ucloud.cn/cli/intro>。
- **Postman / cURL**：适合临时验证，注意 shell 历史里会留下 Secret。

本目录的 `uapi.py` 面向「看懂协议 + 快速只读查询」，生产脚本建议用官方 SDK。

---

## 7. 安全清单

1. **AccessKey 等于账号密码**，泄露即等于账号被接管；只在服务端使用，永远不要放进前端、App、镜像、Git。
2. 日常操作走**子账号 + IAM 策略**（只给需要的 Action），主账号密钥只在必要时用。
3. 在密钥管理页给密钥配 **IP 白名单**，被拒时会返回 `294`。
4. 密钥按季度轮换：先建新密钥 → 灰度切换 → 观察 → 删除旧密钥。
5. 脚本里用环境变量或 `~/.mm/ucloud` 这类 0600 文件注入，不要硬编码。
6. 泄露处置：控制台删除/禁用该 AccessKey → 新建，然后在控制台「操作日志 / 审计」里核对是否有异常调用（UAPI 未开放操作日志查询接口）。
