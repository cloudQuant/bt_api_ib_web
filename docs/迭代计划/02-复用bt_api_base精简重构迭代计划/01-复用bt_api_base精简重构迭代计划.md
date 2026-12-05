# 复用 `bt_api_base` 精简重构迭代计划（对标 `bt_api_okx` / `bt_api_binance`）

- **目标分支**：`dev`
- **基线提交**：`ec15fc7`
- **重构前源码基线**：`src/bt_api_ib_web/` 共 **20 个 Python 文件，总计 4,191 行**；全量测试 `354 passed, 0 warnings`。
- **核心约束**：100% 保持现有公开类名、`__all__`、`pyproject.toml` 插件入口点、REST/WebSocket 行为与投影结构不变，每完成一个重构单元立即通过全量测试并独立原子提交。

---

## 一、现状对比与可复用内容全量分析

参考 `bt_api_okx` 与 `bt_api_binance` 的实现模式，将 `bt_api_ib_web` 当前全部模块逐一对照 `bt_api_base` 进行审计，可归纳为 **6 大可直接复用并大幅减码的模块簇** 与 **4 项必须保留的 IB Client Portal 专有逻辑**：

### 1. 可直接复用 `bt_api_base` 并消除重复代码的模块

| 序号 | `bt_api_ib_web` 现状模块（重构前行数） | 重复/脱节问题 | 可复用的 `bt_api_base` 类/函数 | `bt_api_okx` / `bt_api_binance` 参考实现 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `runtime/base_stream.py` (118) + `runtime/stream.py` (496) | 1) `runtime/base_stream.py` 完整复制了 `ConnectionState` 枚举与 `BaseDataStream` 抽象基类，导致与 `bt_api_base` 类型体系脱节；<br>2) `IbWebDataStream` 与 `IbWebAccountStream` 各自重复实现了约 90% 相同的连接建立、本地免代理、旧连接隔离、JSON/数组解包、重连退避与 `tic` 心跳循环。 | `bt_api_base.feeds.base_stream.BaseDataStream`<br>`bt_api_base.feeds.base_stream.ConnectionState` | `OkxWssData(MyWebsocketApp)`、`BinanceWebSocketAdapter(ExchangeWebSocketAdapter)` 均直接继承 `bt_api_base` 流基类并在单个共享基类中收敛传输生命周期。 |
| 2 | `containers/ib/_base.py` (83) + 6 个业务容器 (`ib_account.py` 249, `ib_bar.py` 133, `ib_order.py` 225, `ib_position.py` 236, `ib_ticker.py` 228, `ib_trade.py` 168；合计 1,322) | 1) 6 个业务容器仅继承私有 `_IbContainerBase`，未继承 `bt_api_base.containers.*` 对应基类，缺少 `AutoInitMixin`（首次 `get_*` 线程安全自动 `init_data()`、`freeze()` 只读发布、`is_frozen()`）、`get_event()` 与 `TickerData` 语义接口；<br>2) 6 个容器文件末尾各自重复定义了 `_first_value`/`_first_present`/`_first_text`/`_optional_float`/`_optional_int` 字典提取函数。 | `AccountData`, `BarData`, `OrderData`, `PositionData`, `TickerData`, `TradeData` (`AutoInitMixin`)<br>`bt_api_base.functions.utils.{from_dict_get_float, from_dict_get_int, from_dict_get_string}` | `OkxAccountData(AccountData)`、`OkxBarData(BarData)`、`OkxOrderData(OrderData)`、`OkxPositionData(PositionData)`、`OkxTickerData(TickerData)`、`OkxTradeData(TradeData)` 全部继承 `bt_api_base` 基类并复用 `from_dict_get_*`。 |
| 3 | `exchange_data.py` (199) | 1) 手动 `import yaml` + `open()` 读取 `configs/ib.yaml`；<br>2) `_validate_path_param` 与 `runtime/feed.py` 的 `_validate_url_segment` 完整重复；<br>3) `ib.yaml` 定义的 5 条 `rate_limits` 未接入 `bt_api_base.rate_limiter`；<br>4) 4 个资产子类重复编写 `__init__` 模板代码。 | `bt_api_base.functions.utils.read_yaml_file`<br>`bt_api_base.rate_limiter.{RateLimiter, RateLimitRule, RateLimitScope, RateLimitType}` | `OkxExchangeData` / `BinanceExchangeData` 复用 `read_yaml_file` 与 `ExchangeConfig`，`OkxRequestData` / `BinanceRequestData` 复用 `RateLimiter`。 |
| 4 | `runtime/browser_cookies.py` (219) | 手写 `_is_valid_cookie_name` 与 `_is_valid_cookie_value` 控制字符/分隔符校验，与 `HttpClient._build_cookie_header` 完全重复。 | `bt_api_base.feeds.http_client.HttpClient._build_cookie_header` | 统一由 `bt_api_base` 的 `HttpClient` 维护 HTTP 头与 Cookie 安全边界。 |
| 5 | `runtime/session.py` (344) | 手写布尔字符串集合、URL scheme/netloc 校验与超时正整数校验，未复用 `bt_api_base` 已有的 `IbWebAuthConfig` 与环境变量布尔常量。 | `bt_api_base.auth_config.IbWebAuthConfig`<br>`bt_api_base.functions.utils.{_TRUTHY_STRINGS, _FALSY_STRINGS}` | `bt_api_base.auth_config` 已专门为 IB Web 预置了 `IbWebAuthConfig`（含 URL/bool/timeout 校验与 `to_redacted_dict()`）。 |
| 6 | `runtime/feed.py` (1,231) | 1) `super().__init__(data_queue)` 已创建 `self._http_client = HttpClient(...)`，但子类又重复创建第二个 `self._http = HttpClient(...)` 实例；<br>2) `IbWebRequestData.__init__` 无条件先实例化 `IbWebExchangeDataStock()`，`IbWebRequestDataFuture.__init__` 再二次覆盖为 `IbWebExchangeDataFuture()`；<br>3) 文件底部重复实现了 120+ 行字典多键查找与有限浮点数/整数转换辅助函数（与 `containers/ib/_base.py` 重复），手写 `dict(extra_data)` 合并而非复用 `update_extra_data`，且未绑定 `IbWebAuthConfig` 与 `RateLimiter`。 | `Feed._http_client` / `Feed.disconnect`<br>`IbWebAuthConfig`<br>`RateLimiter`<br>`bt_api_base.functions.utils.update_extra_data` | `OkxRequestData(Feed)` 与 `BinanceRequestData(Feed)` 直接复用 `Feed._http_client`、`RateLimiter`、`update_extra_data` 及统一配置初始化。 |

### 2. 已正确复用、保持不动的部分

- `plugin.py`：已直接复用 `bt_api_base.balance_utils.simple_balance_handler` 与 `PluginInfo`。
- `normalization_policy.py` + `pyproject.toml` entry-points：已直接复用 `LegacyOrderProvenancePolicy`、`build_provider_order_source_aliases`、`project_legacy_order_identity`、`legacy_order_request_projection`、`legacy_fee_projection`、`legacy_order_side_candidates` 等全部策略入口。
- `containers/ib/ib_contract.py`：IB 专有合约描述 dataclass（STK/FUT/OPT/CASH），无冗余重复，保留原样。

### 3. 属于 IB Client Portal 协议特性、不可盲目替换为加密货币逻辑的部分

- Cookie 提取（浏览器 / Netscape `#HttpOnly_` / JSON `0o600` 原子持久化）与 `/iserver/auth/status`、`/iserver/reauthenticate` 会话保活；
- 本地 Gateway HTTPS/HTTP 协议自动回退（`_maybe_switch_local_protocol`）；
- `symbol -> conid` 合约检索解析（`/trsrv/stocks` + `/iserver/secdef/search`）与快照预热判定；
- `/iserver/reply/{replyId}` 多级下单风险确认闭环；
- Client Portal 文本帧 WebSocket 协议（`smd+{conid}+{json}`、`sacct`、`sor`、`spl+{acct}`、`str`、`tic` 心跳与 JSON 批量数组推送）。
> 注：IB WebSocket 发送的是非 JSON 前缀帧（如 `smd+265598+{"fields":["31"]}` 和 `tic`），而 `bt_api_base.feeds.my_websocket_app.MyWebsocketApp.subscribe()` 强制 `json.dumps` 序列化且绑定 `ExchangeData.get_wss_path(**kwargs)` 模板，因此流层应复用 `bt_api_base.feeds.base_stream.BaseDataStream` 而非强套 `MyWebsocketApp`。

---

## 二、兼容性不变量检查清单

1. **容器继承兼容性**：
   - `AccountData` / `OrderData` / `PositionData` / `TradeData` 的 `super().__init__` 会将 `self.exchange_name` 置为 `None`，子类必须在 `super().__init__` 之后显式设置 `self.exchange_name = 'IB'`、`self.symbol_name = symbol_name`、`self.asset_type = asset_type`，保证构造后未调用 `init_data()` 时直接读取属性（如 `account.exchange_name == 'IB'`、`account.account_id is None`）仍与原行为一致。
   - `bt_api_base` 六个容器基类的 `__str__` / `__repr__` 默认抛出 `NotImplementedError`，必须在 `_IbContainerMixin` 中提供安全的默认 `__str__` / `__repr__` 实现（`IbOrderData` 保留既有 `IbOrder(...)` 格式）。
   - 保留各容器原有的 `get_all_data()` 键名集合及 `get_balance_projection()`、`get_position_projection()`、`get_market_projection()` 投影字典结构。
2. **HTTP 客户端单实例别名兼容**：
   - `IbWebRequestData` 复用 `Feed._http_client` 后，保留 `_http` 属性别名指向 `self._http_client`，确保外部代码与单测访问 `feed._http` / `feed._http_client` 指向同一底层客户端且 `disconnect()` 同步关闭。
3. **测试桩无构造初始化兼容**：
   - 部分单测通过 `object.__new__(IbWebRequestData)` 构造轻量测试桩（未执行 `__init__`），辅助属性访问（如 `_params`、`_http_client`）需具备安全回退。
4. **`session.py` 测试桩兼容**：
   - `runtime/session.py` 保留 `requests.post` / `requests.get` 调用入口，兼容既有 monkeypatch 契约，内部配置归一化复用 `IbWebAuthConfig` 与 `bt_api_base.functions.utils`。

---

## 三、原子重构任务拆解

| 编号 | 模块范围 | 重构内容 | 状态 | Commit |
| :--- | :--- | :--- | :---: | :---: |
| `R02-01` | `runtime/base_stream.py`, `runtime/stream.py`, `tests/test_stream_messages.py` | `runtime/base_stream.py` 直接重导出 `bt_api_base.feeds.base_stream.{BaseDataStream, ConnectionState}`；在 `runtime/stream.py` 中基于 `BaseDataStream` 抽取 `_IbWebWsStreamBase` 统一连接、重连、心跳与消息解包，精简 `IbWebDataStream` 与 `IbWebAccountStream`。 | 待执行 | - |
| `R02-02` | `containers/ib/_base.py`, `ib_account.py`, `ib_bar.py`, `ib_order.py`, `ib_position.py`, `ib_ticker.py`, `ib_trade.py`, `tests/test_ib_*_integration.py` | 6 个容器全面继承 `bt_api_base.containers.*` (`AccountData`/`BarData`/`OrderData`/`PositionData`/`TickerData`/`TradeData` + `AutoInitMixin`)，在 `_base.py` 基于 `from_dict_get_*` 收敛通用解析器，删除 6 处重复 helper 与冗余基类样板方法，补齐继承与 `AutoInitMixin`/`freeze()` 契约测试。 | 待执行 | - |
| `R02-03` | `exchange_data.py`, `runtime/browser_cookies.py`, `runtime/session.py`, `runtime/feed.py`, `tests/test_runtime_feed_config.py` | 复用 `read_yaml_file`、`RateLimiter`、`HttpClient._build_cookie_header`、`IbWebAuthConfig`、`Feed._http_client`（消除双 `HttpClient` 实例）、`update_extra_data` 与共享解析工具；精简 `IbWebExchangeData*` 与 `IbWebRequestData*` 子类并补充复用契约测试。 | 待执行 | - |
| `R02-04` | `docs/迭代计划/02-复用bt_api_base精简重构迭代计划/01-复用bt_api_base精简重构迭代计划.md` | 汇总重构前后逐文件行数对比表、回填全部原子提交哈希并完成全量回归校验。 | 待执行 | - |
