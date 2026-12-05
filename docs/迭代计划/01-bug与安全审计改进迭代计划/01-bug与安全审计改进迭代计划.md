# `bt_api_ib_web` BugHunter 与安全审计改进迭代计划

- **审计日期**：2026-12-05
- **基线分支 / Commit**：`dev` (`14a9523`)
- **审计方法**：`claude-bughunter`（状态转换、并发与生命周期、假值/数值边界、契约一致性）+ `security-audit-skill`（信任边界、凭据与会话卫生、传输层 TLS/重定向防护、注入与路径遍历防护、CI 供应链最小权限）
- **基线测试状态**：`321 passed, 9 warnings`
- **完成测试状态**：`354 passed, 0 warnings`

---

## 一、架构上下文、信任边界与必须保持的公共契约

1. **外部入口与不可信输入边界**：
   - 本地配置与凭据源：环境变量 `IB_WEB_*`、`.env`、JSON / Netscape Cookie 文件、浏览器 Cookie 库及调用方传入的 `kwargs` / `extra_data`。
   - 远端/本地网关交互：Interactive Brokers Client Portal REST API（`/iserver/*`、`/portfolio/*`、`/trsrv/*`）与 WebSocket 流（`/v1/api/ws`）。所有来自 HTTP/WS 的响应（特别是订单预检回复 `id`、行情快照字段、K 线与订单/成交负载）均视为外部不可信数据，必须经过类型与格式校验。
2. **必须保持不变的公共契约（Invariants）**：
   - 顶层导出符号：`bt_api_ib_web.__all__`、`bt_api_ib_web.runtime.__all__`、`bt_api_ib_web.containers.ib.__all__`、`bt_api_ib_web.normalization_policy.__all__`。
   - 插件注册与 Entry Points：`register_plugin(registry)` 注册 `IB_WEB___STK` 与 `IB_WEB___FUT` 的 feed、`exchange_data` 和 `balance_handler`；导入包本身不产生注册副作用。
   - 容器既有行为锁：`IbContract.to_dict()` 排除空值/零值（由 `tests/containers/ib/test_ib_contract.py` 锁定）；`IbOrderData` 对 `status="Submitted"` 映射为 `OrderStatus.ACCEPTED`（由 `tests/containers/ib/test_ib_order.py` 锁定）；`IbWebExchangeData` 全部 REST/WSS 路径模板键名与 `ib.yaml` 保持一致。

---

## 二、问题总览与跟踪矩阵

| 编号 | 维度 | 严重级别 | 模块 / 文件 | 核心问题摘要 | 状态 | Commit |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `IBW-01` | Security / Bug | High | `configs/ibkr_cookies.json`, `.gitignore`, `runtime/browser_cookies.py` | 移除 Git 追踪的会话 Cookie 文件；Cookie 落盘强制 `0o600` 原子写入；修复 `#HttpOnly_` Netscape 解析、空键过滤与 `urlparse` 域名提取 | Completed | `e0e06ee` |
| `IBW-02` | Security / Bug | High | `runtime/session.py` | 默认启用 `verify_ssl=True` 对齐 `bt_api_base`；移除导入期全局 `urllib3.disable_warnings`；禁用重定向、关闭 `Response`、防护非 JSON 200 响应及安装态 `project_root()` 越界 | Completed | `f2b52c5` |
| `IBW-03` | Security / Bug | High | `runtime/feed.py`, `exchange_data.py` | 修复 `overrides` 屏蔽全部 `IB_WEB_*` 环境变量的缺陷；修复 `disconnect()` 泄漏父类 `HttpClient` 与 `AsyncBase` 后台线程；增加路径参数/Bearer 头安全校验与异常日志脱敏 | Completed | `3d77992` |
| `IBW-04` | Bug / Trading Safety | Critical | `runtime/feed.py` | 修复 `_parse_order_type` 未知方向静默下成 `BUY` 单、止损单丢失价格、`aux_price=0.0` 假值丢弃、`tif_map` 未生效及多级订单警告确认未闭环 | Completed | `e52ce6e` |
| `IBW-05` | Bug / Performance | High | `runtime/feed.py` | 修复 `get_kline` 将 `bar` 与 `period` 颠倒并传入非法 `bar="100"`；利用 `_subscribed_conids` 消除 `get_tick` 重复 500ms 阻塞；修复 `resolve_conid` 大小写、`bool` 陷阱与搜索回退 | Completed | `180885e` |
| `IBW-06` | Bug / Concurrency | High | `runtime/feed.py` | 补齐 `_capabilities()` 声明的 `query_order`、`cancel_all`、`make_orders` 实现；修复 `get_position` 误抛 `NotImplementedError` 与吞异常；修复 `_ensure_session` 单调时钟与锁竞态 | Completed | `7d16a2e` |
| `IBW-07` | Bug / Concurrency | High | `runtime/base_stream.py`, `runtime/stream.py` | 修复 WS JSON 数组消息被静默丢弃、重连过早重订阅、心跳线程累积泄漏、旧连接回调竞态、`_build_ws_url` 重复后缀、`wait_connected` 死循环与默认 TLS/握手鉴权头 | Completed | `14dcef6` |
| `IBW-08` | Bug / Data Integrity | High | `containers/ib/_base.py`, `containers/ib/ib_ticker.py` | 修复 `IbTickerData` 将非法文本/状态前缀价格静默污染为 `0.0`、`_to_int`/`_to_float` 拒绝 `bool`/`NaN`/`Inf` 与浮点整数转换崩溃，补齐 `7059`/`70`/`71`/`7291`/`_updated` 字段映射 | Completed | `6c73712` |
| `IBW-09` | Bug / Compatibility | Medium | `containers/ib/ib_bar.py` | 兼容 Client Portal `/iserver/marketdata/history` 原生单字母 K 线字段 (`t`/`o`/`h`/`l`/`c`/`v`) 并保持 `0.0` 与空值边界一致 | Completed | `e333212` |
| `IBW-10` | Bug / Trading Safety | High | `containers/ib/ib_order.py`, `containers/ib/ib_trade.py`, `normalization_policy.py` | 修复 `IbTradeData` 将 Client Portal `"B"`/`"BUY"` 买单成交反转为 `'sell'`；补齐订单与成交容器的 Client Portal 原生字段别名、状态映射与 `None` 防护 | Completed | `66d493f` |
| `IBW-11` | Bug / Data Integrity | Medium | `containers/ib/ib_account.py`, `containers/ib/ib_position.py` | 修复 `IbAccountData` 遇到 `None` 提前终止别名回退及 `Currency=None` 字符串化；修复 `IbPositionData` 未提供市价时注入假 `0.0` 市价 | Completed | `efc81a3` |
| `IBW-12` | Security / Engineering | Low | `.github/workflows/ci.yml`, `.github/workflows/publish.yml`, `pyproject.toml`, `README.md`, `docs/index.md` | 补齐 CI 最小权限 `permissions`、`dev` 分支触发、`timeout-minutes` 与 `publish_target` 路由；注册 pytest markers 消除全部告警；同步中英文文档 | Completed | `36e76a2` |

---

## 三、逐项详细分析与修复方案

### `IBW-01` [Security / High] 会话凭据文件追踪清理、落盘权限加固与 Cookie 解析修复
- **证据定位**：
  - `src/bt_api_ib_web/configs/ibkr_cookies.json:1-7`：版本库直接追踪了会话 Cookie JSON 文件。
  - `src/bt_api_ib_web/runtime/browser_cookies.py:124-128`：`save_cookies_to_file()` 使用普通 `open('w')`，未限制 `0o600` 权限且非原子覆盖。
  - `src/bt_api_ib_web/runtime/browser_cookies.py:36, 72-80, 92-99`：域名使用 `split(':')[0]` 解析；JSON 列表缺少 `name`/`key` 时生成空键 `""`；Netscape 格式跳过 `#HttpOnly_` 行并用 `strip()` 截断空值列。
- **修复方案**：
  - 执行 `git rm` 移除追踪的 `src/bt_api_ib_web/configs/ibkr_cookies.json`，在 `.gitignore` 中忽略 `ibkr_cookies.json` 与 `**/ibkr_cookies*.json`。
  - `save_cookies_to_file()` 通过 `tempfile.mkstemp` 在目标目录创建 `0o600` 临时文件写入后 `os.replace()` 原子替换，并校验键值不含控制字符与分号。
  - 修复 `get_cookies_from_netscape()` 剥离 `#HttpOnly_` 前缀后再判断注释行，使用 `rstrip('\r\n')` 保留空值列；修复 `get_cookies_from_file()` / `extract_cookie_string()` 忽略空键与 `None` 值；修复 `get_cookies_from_browser()` 使用 `urlparse` 提取主机名。

### `IBW-02` [Security / High] 会话传输层默认 TLS 校验、局部告警控制与路径解析修复
- **证据定位**：
  - `src/bt_api_ib_web/runtime/session.py:13`：模块顶层调用 `urllib3.disable_warnings(...)`。
  - `src/bt_api_ib_web/runtime/session.py:16-18, 102, 146-186`：`project_root()` 固定取 `parents[3]`；`verify_ssl` 默认 `False`；`requests.post`/`get` 未禁用重定向、未关闭响应且 `fetch_accounts()` 未捕获非 JSON `ValueError`。
- **修复方案**：
  - 移除顶层 `urllib3.disable_warnings`，在 `verify_ssl=False` 请求时通过 `warnings.catch_warnings()` 局部抑制 `InsecureRequestWarning`。
  - 将 `load_ib_web_settings`、`auth_status`、`fetch_accounts`、`cookies_are_authenticated` 默认 `verify_ssl` 改为 `True`（显式配置 `False` 时仍允许本地自签名网关访问）。
  - 为 `requests.post`/`get` 添加 `allow_redirects=False`，确保响应对象及时关闭，并在 `fetch_accounts()` 中捕获 `ValueError` 返回 `[]`。
  - `project_root()` 检测 `parents[3] / 'pyproject.toml'` 是否存在，不存在时回退至 `Path.cwd()`。

### `IBW-03` [Security / Bug / High] `IbWebRequestData` 配置覆盖、连接生命周期与路径/请求头安全加固
- **证据定位**：
  - `src/bt_api_ib_web/runtime/feed.py:25-40`：`overrides` 中传入默认非空值，导致 `load_ib_web_settings` 永远读不到 `IB_WEB_*` 环境变量与 `.env`。
  - `src/bt_api_ib_web/runtime/feed.py:23, 50-55, 250-253`：未调用 `super().disconnect()`，泄漏父类 `Feed._http_client` 与 `AsyncBase._loop_thread`。
  - `src/bt_api_ib_web/runtime/feed.py:95-100, 381-440` & `src/bt_api_ib_web/exchange_data.py:53, 108-122`：URL 路径段与 `Authorization` 头缺少非法字符校验；`base_url` 未去除尾部 `/`；异常日志未调用 `sanitize_text`；`get_snapshot_fields_str([])` 将空列表回退为默认列表；未知 `asset_type` 抛原始 `KeyError`。
- **修复方案**：
  - 仅将调用方显式提供的非 `None` 参数放入 `overrides`，对齐默认 `verify_ssl=True`，规范化 `base_url`（校验 `http`/`https` scheme 并去除尾部 `/`）。
  - `__init__` 失败时及 `disconnect()` 中调用 `super().disconnect()`，并在 `connect()`/`disconnect()` 中同步 `FeedConnectionState`。
  - 严格校验 `access_token`、`account_id`、`order_id`、`reply_id` 及 `get_rest_url` 路径参数（禁止空串、`/`、`\`、`..`、`?`、`#`、空白与控制字符）；日志统一通过 `sanitize_text` 脱敏；修复 `exchange_data.py` 中的 `asset_type` 校验与 `get_snapshot_fields_str`。

### `IBW-04` [Bug / Critical] 实盘下单方向校验、止损/限价参数处理与多级警告确认
- **证据定位**：
  - `src/bt_api_ib_web/runtime/feed.py:391-434, 495-512`：`_parse_order_type` 对未知前缀静默返回 `'BUY'`；`STP` 单未映射 `price`；`aux_price=0.0` 因真值判断丢失；未校验 `volume` 与必填价格；`tif` 未走 `tif_map`；`_handle_order_reply` 仅处理单层确认。
- **修复方案**：
  - `_parse_order_type` 要求显式识别 `buy`/`sell`（或读取 `extra_data['side']`），否则抛出 `ValueError`；未知订单类型同样抛出 `ValueError`。
  - `make_order` 校验 `volume` 为正有限数（拒绝 `bool`），校验 `LMT`/`STP_LMT`/`STP` 价格参数完整性并保留合法 `0.0` 价差价格，通过 `tif_map` 归一化 `tif`。
  - `_handle_order_reply` 支持最多 5 轮链式警告确认、防重复 ID 循环，并支持 `auto_confirm=False` 透传原始警告响应。

### `IBW-05` [Bug / High] 历史 K 线参数修正、行情快照预热优化与合约 `conid` 解析修复
- **证据定位**：
  - `src/bt_api_ib_web/runtime/feed.py:283-295, 362-399, 482-493`：`get_kline` 将 `period` 与 `bar` 颠倒并传 `bar=str(count)`；`get_tick` 忽略 `_subscribed_conids` 每次休眠 `0.5s`；`_resolve_conid_param` 未排除 `bool` 与 `<= 0`；`resolve_conid` 大小写敏感且无回退。
- **修复方案**：
  - `get_kline` 将映射后的粒度放入 `bar`，根据 `(period, count)` 计算合法 IB 回溯跨度放入 `period`（支持 `duration` / `extra_data['period']` 与 `outside_rth` 覆盖），校验 `count > 0`。
  - `get_tick` 结合 `_subscribed_conids` 与快照字段完备性判断，仅在首次预热或快照未返回目标字段时等待并二次拉取。
  - `_resolve_conid_param` 拒绝 `bool` 与非正整数；`resolve_conid` 支持大小写无关匹配、非字典响应防护及 `/iserver/secdef/search` 回退。

### `IBW-06` [Bug / High] 补齐声明能力实现、修复 `get_position` 与 `_ensure_session` 并发控制
- **证据定位**：
  - `src/bt_api_ib_web/runtime/feed.py:80-94, 258-271, 451-480`：缺少 `query_order`、`cancel_all`、`make_orders`；`get_position` 强制 `has_cookies()` 并吞异常；`_ensure_session` 使用 `time.time()` 且失败后仍锁定 60 秒冷却期。
- **修复方案**：
  - 实现 `query_order`、`cancel_all`、`make_orders` 以匹配 `_capabilities()`。
  - `get_position` 直接请求 `/portfolio/{account_id}/positions/{page_id}`（校验非负整数 `page_id`，支持按 `symbol`/`conid` 过滤），透传真实异常；`get_deals` 支持 `days` / `accountId` 参数。
  - `_ensure_session` 改用 `time.monotonic()`、锁内重采样时间、校验 `isinstance(result, dict)`，仅在会话有效时更新 `_last_session_check`。

### `IBW-07` [Bug / Concurrency / High] WebSocket 流并发安全、重连恢复与消息路由修复
- **证据定位**：
  - `src/bt_api_ib_web/runtime/base_stream.py:62-89` & `src/bt_api_ib_web/runtime/stream.py:18-282`。
- **修复方案**：
  - `BaseDataStream.start()` 增加运行态幂等保护；`wait_connected()` 使用 `time.monotonic()` 并防止非正 `interval` 死循环。
  - `IbWebDataStream` 与 `IbWebAccountStream`：默认 `verify_ssl=True`，支持 `cookies` / `access_token` 握手头；修复 `_build_ws_url` 与 IPv6 `::1` 判断；发送前严格校验正整数 `conid` 与合法 `account_id`；通过 `threading.Event` 与绑定当前 `ws` 实例消除心跳线程泄漏和阻塞式关闭，忽略已淘汰 `ws` 的迟到回调；在 `_on_open` 中重置 `_reconnect_delay` 并重放全部动态订阅；支持 JSON 数组消息展开与完整主题路由。

### `IBW-08` [Bug / High] 容器数值解析安全与 `IbTickerData` 行情映射修复
- **证据定位**：
  - `src/bt_api_ib_web/containers/ib/_base.py:6-18` & `src/bt_api_ib_web/containers/ib/ib_ticker.py:42-60, 155-170`。
- **修复方案**：
  - `_base.py`：提取有限浮点数/整数解析函数，拒绝 `bool`、`NaN`、`Inf`，支持千分位与浮点整数字符串转换。
  - `ib_ticker.py`：修复 `_optional_float` / `_optional_int` 在无法解析时返回 `None` 而非 `0.0`，支持剥离 IB 快照价格前缀（`C`/`H`），并补充 `7059`（成交量）、`70`（最高价）、`71`（最低价）、`7291`（收盘价）、`_updated`（时间戳）回退键。

### `IBW-09` [Bug / Medium] `IbBarData` 兼容 Client Portal 历史 K 线原生字段
- **证据定位**：`src/bt_api_ib_web/containers/ib/ib_bar.py:32-42`。
- **修复方案**：保留 `date`/`open`/`high`/`low`/`close`/`volume`/`wap`/`barCount` 优先级，回退支持 Client Portal 历史接口的 `t`/`time`、`o`、`h`、`l`、`c`、`v`，保证 `0.0` 值不丢失且空负载默认行为不变。

### `IBW-10` [Bug / High] `IbOrderData` / `IbTradeData` 方向修正、Client Portal 字段兼容与标准化策略同步
- **证据定位**：`src/bt_api_ib_web/containers/ib/ib_order.py:10-68, 95-115`、`src/bt_api_ib_web/containers/ib/ib_trade.py:35-82`、`src/bt_api_ib_web/normalization_policy.py:17-33`。
- **修复方案**：
  - `IbTradeData`：识别 `BOT`/`BUY`/`B` 为 `'buy'`、`SLD`/`SELL`/`S` 为 `'sell'`；兼容 `execution_id`、`order_id`、`cOID`/`order_ref`、`size`、`trade_time`/`trade_time_r`、`symbol`、`commission_currency`/`currency`。
  - `IbOrderData`：兼容 `order_id`、`cOID`/`order_ref`、`side`、`totalSize`/`quantity`/`origQty`、`price`、`stop_price`、`timeInForce`、`filledQuantity`/`cumFill`、`remainingQuantity`/`leavesQty`、`avgPrice`、`lastExecutionTime_r`/`lastExecutionTime`、`ticker`/`symbol`；防止 `None` 转为 `"None"`；补充 `PartiallyFilled`、`Canceled`、`Expired` 与大小写不敏感状态映射。
  - `ProviderNormalizationPolicy`：补充 Client Portal 原生订单与成交字段别名，保持既有字段全集超集兼容。

### `IBW-11` [Bug / Medium] `IbAccountData` 与 `IbPositionData` 空值边界及市价投影修复
- **证据定位**：`src/bt_api_ib_web/containers/ib/ib_account.py:41-81, 161-165`、`src/bt_api_ib_web/containers/ib/ib_position.py:76-89, 169-196`。
- **修复方案**：
  - `IbAccountData`：`_first_value` 跳过 `None` 与 `""`（保留 `0`/`0.0`），提取顶层 `Currency`/`currency` 或嵌套摘要对象中的 `currency`，避免 `Currency=None` 变为 `"None"`。
  - `IbPositionData`：对 `market_price_val` 使用可选有限浮点解析（未提供时保持 `None`，显式提供 `0` 时保留 `0.0`），避免无市价负载在 `get_position_projection()` 中注入假 `0.0` 市价。

### `IBW-12` [Security / Engineering / Low] CI 工作流加固、Pytest 标记注册与文档同步
- **证据定位**：`.github/workflows/ci.yml`、`.github/workflows/publish.yml`、`pyproject.toml`、`README.md`、`docs/index.md`。
- **修复方案**：
  - `ci.yml` 增加顶层 `permissions: contents: read`、纳入 `dev` 分支触发、为 `publish` 任务补齐 `timeout-minutes: 15`。
  - `publish.yml` 增加 `timeout-minutes: 15` 并按 `inputs.publish_target` 支持 `testpypi` 与 `pypi` 发布。
  - `pyproject.toml` 注册 `kline`、`ticker`、`orderbook` markers 消除全部测试运行期警告；同步更新中英文 `README.md` 与 `docs/index.md`，并新增工作流与文档契约测试。
