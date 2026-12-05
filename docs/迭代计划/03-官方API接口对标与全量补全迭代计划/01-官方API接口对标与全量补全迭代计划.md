# 官方 API 接口对标与全量补全迭代计划

- **目标分支**：`dev`
- **基线提交**：`a3d334e`（`357 passed, 0 warnings`）
- **官方参考规范**：
  - IBKR Web API Documentation (`https://www.interactivebrokers.com/docs/web-api/v1/`)
  - IBKR Campus Web API Reference (`https://www.interactivebrokers.com/campus/ibkr-api-page/webapi-doc/`)
  - IBKR Web API OpenAPI v2.9.0 & Client Portal WebSocket AsyncAPI v1.0.0 (`/v1/api/ws`)
- **对标架构参考**：`bt_api_okx/src/bt_api_okx/feeds/live_okx/mixins/`（按业务域切分 Mixin + 显式签名 + `async_*` 异步方法）与 `bt_api_binance/src/bt_api_binance/feeds/`（`rest_market.py`、`rest_trade.py`、`portfolio.py`、`async_rest.py`）。

---

## 一、官方 API 全域差距分析（Gap Analysis）

重构前 `IbWebRequestData` 仅实现了 **14 个基础同步方法**，缺少全部 `async_*` 异步方法、缺少 `OPT`/`CASH` 请求 Feed 子类，且大量官方核心交易、风控试算、账户账本、扫描器、预警与 WebSocket 深度/历史流/退订能力尚未覆盖：

| 业务域 | 已实现能力 | 缺失的官方 API 接口与能力 |
| :--- | :--- | :--- |
| **1. 会话与认证 (Session & OAuth)** | `POST /iserver/auth/status`<br>`POST /iserver/reauthenticate` | `POST /tickle`（会话保活与获取 `session` ID）、`POST /iserver/auth/ssodh/init`（初始化经纪交易会话）、`GET /sso/validate`、`POST /logout`、`POST /oauth2/api/v1/token`、OAuth 1.0a（`request_token`/`access_token`/`live_session_token`）、`POST /gw/api/v1/sso-sessions`、`get_server_time` |
| **2. 合约、期权链与汇率 (Contracts & SecDef)** | `GET /trsrv/stocks`<br>`GET /iserver/secdef/search`<br>`GET /iserver/secdef/info`（仅内部调用） | `GET /trsrv/futures`、`GET /trsrv/secdef`、`GET /trsrv/secdef/schedule`（交易时段表）、`GET /trsrv/all-conids`、`GET /iserver/contract/{conid}/info`、`GET /iserver/contract/{conid}/info-and-rules`、`GET /iserver/contract/{conid}/algos`、`POST /iserver/contract/rules`、`POST /iserver/secdef/search`、`GET /iserver/secdef/info`（公开期权/期货合约详情）、`GET /iserver/secdef/strikes`（期权链行权价）、`GET /iserver/secdef/bond-filters`、`GET /iserver/currency/pairs`、`GET /iserver/exchangerate`、`get_exchange_info` |
| **3. 行情与 HMDS 历史数据 (Market Data & HMDS)** | `GET /iserver/marketdata/snapshot`（单标的）<br>`GET /iserver/marketdata/history` | 多 `conid` 批量快照 `get_market_snapshot`、`POST /iserver/marketdata/unsubscribe`（单合约退订）、`GET /iserver/marketdata/unsubscribeall`（全量退订）、`GET /md/regsnapshot`（监管 NBBO 快照）、`GET /hmds/history`（HMDS 历史 K 线） |
| **4. 订单、改单、试算与高级订单 (Orders & What-If)** | `POST /iserver/account/{accountId}/orders`（基础单/批量单）<br>`DELETE .../order/{orderId}`<br>`GET .../order/status/{orderId}`<br>`GET /iserver/account/orders`<br>`GET /iserver/account/trades` | `POST /iserver/account/{accountId}/order/{orderId}`（`modify_order`/`amend_order` 改单及警告自动确认）、`POST /iserver/account/{accountId}/orders/whatif`（`preview_order`/`whatif_order` 保证金与佣金试算）、`POST /iserver/reply/{replyId}`（显式回复接口）、`POST /iserver/notification`（回复服务端提示）、`POST /iserver/questions/suppress` 与 `/suppress/reset`（警告消息抑制/重置）；以及高级订单字段：组合价差单 `conidex`、金额单 `cashQty`、外汇兑换单 `fxQty`/`isCcyConv`、括号子单 `parentId`、OCA 组 `ocaGroup`、追踪止损 `trailingAmt`/`trailingType`、IB 算法单 `strategy`/`strategyParameters`、`outsideRTH`、`useAdaptive` |
| **5. 经纪账户、投资组合与绩效分析 (Accounts, Portfolio & PA)** | `GET /iserver/account/{accountId}/summary`<br>`GET /portfolio/{accountId}/positions/{pageId}` | `GET /iserver/accounts`、`POST /iserver/account`（切换主交易账户）、动态账户搜索/设置、`GET /iserver/account/pnl/partitioned`（分区实时盈亏）、分项摘要（`available_funds`/`balances`/`margins`/`market_value`）、`GET /acesws/{accountId}/signatures-and-owners`、`GET /portfolio/accounts`、`GET /portfolio/subaccounts`、`GET /portfolio/subaccounts2`、`GET /portfolio/{accountId}/meta`、`GET /portfolio/{accountId}/summary`、`GET /portfolio/{accountId}/ledger`（多币种现金分类账）、`GET /portfolio/{accountId}/allocation`、`POST /portfolio/allocation`、`GET /portfolio2/{accountId}/positions`（无缓存近实时持仓）、`GET /portfolio/{accountId}/position/{conid}`、`GET /portfolio/positions/{conid}`、`GET /portfolio/{accountId}/combo/positions`（组合持仓）、`POST /portfolio/{accountId}/positions/invalidate`；以及 PortfolioAnalyst：`POST /pa/performance`、`POST /pa/allperiods`、`POST /pa/transactions` |
| **6. 扫描器、预警、自选股、FYI 与账户管理** | 仅 `ib.yaml` 声明部分路径，无 Python 方法 | 市场扫描器（`/iserver/scanner/params`、`/iserver/scanner/run`、`/hmds/scanner/params`、`/hmds/scanner/run`）、价格预警（`/iserver/account/{accountId}/alerts`、`/alert`、`/alert/{alertId}`、`/alert/activate`、`/mta`）、自选股（`/iserver/watchlists`、`/iserver/watchlist` CRUD）、FYI 通知与免责声明（`/fyi/*` 全部 10 个端点）、FA 分配管理（`/iserver/account/allocation/*` 全部 8 个端点）、Account Management（`/gw/api/v1/*` 账户/出入金/报表/枚举） |
| **7. 异步接口与多资产 Feed (`AsyncBase` + `OPT`/`CASH`)** | 继承 `Feed` 但 `async_*` 全为 `NotImplementedError`；仅有 `STK`/`FUT` Feed | 实现 `_async_request`、`async_callback`、`push_data_to_queue` 及全套 `async_get_tick`、`async_get_depth`、`async_get_kline`、`async_make_order`、`async_modify_order`、`async_preview_order`、`async_cancel_order`、`async_cancel_all`、`async_query_order`、`async_get_open_orders`、`async_get_deals`、`async_get_account`、`async_get_balance`、`async_get_position`、`async_get_exchange_info`、`async_get_server_time`；补齐 `IbWebRequestDataOption` 与 `IbWebRequestDataForex` |
| **8. WebSocket 全频道支持 (`/v1/api/ws`)** | 仅支持 `smd+` 订阅与 `sacct`/`sor`/`spl`/`str` 基础订阅 | 补齐行情退订 `umd+{conid}+{}`、支持 `conid@EXCHANGE` 路由、深度账本 `sbd+{acctId}+{conId}+{exchange}` / `ubd+{acctId}`、流式历史 K 线 `smh+{conId}+{params}` / `umh+{serverId}`、订单/盈亏/成交退订（`uor+{}`、`upl+{}`、`utr`）、非浏览器会话 `{"session": sessionId}` 初始认证帧，以及 `act`/`sts`/`ntf`/`blt` 推送分类路由 |

---

## 二、架构组织方案（对标 `bt_api_okx` & `bt_api_binance`）

在 `src/bt_api_ib_web/runtime/mixins/` 下按官方 API 业务域拆分独立 Mixin 模块，由 `IbWebRequestData` 统一组合继承，既保证单一文件清晰内聚，又让所有资产子类（`STK`/`FUT`/`OPT`/`CASH`）自动具备完整 API 能力：

- `src/bt_api_ib_web/runtime/mixins/__init__.py`
- `src/bt_api_ib_web/runtime/mixins/session_mixin.py`（会话保活、SSODH、OAuth 1.0a/2.0、服务器时间）
- `src/bt_api_ib_web/runtime/mixins/contract_mixin.py`（合约、期货/期权链、交易规则、算法参数、汇率、`get_exchange_info`）
- `src/bt_api_ib_web/runtime/mixins/market_data_mixin.py`（批量快照、监管快照、行情退订、HMDS 历史 K 线）
- `src/bt_api_ib_web/runtime/mixins/order_mixin.py`（改单、What-If 试算、警告抑制/回复、组合单/金额单/追踪单/算法单构建）
- `src/bt_api_ib_web/runtime/mixins/portfolio_mixin.py`（经纪账户、子账户、多币种分类账、`portfolio2` 实时持仓、组合持仓、分区 PnL、`/pa/*` 绩效与流水）
- `src/bt_api_ib_web/runtime/mixins/scanner_alerts_mixin.py`（市场扫描器、预警、自选股、FYI 通知、FA 分配与 `/gw/api/v1/*` 账户管理）
- `src/bt_api_ib_web/runtime/mixins/async_mixin.py`（基于 `Feed.submit` + `HttpClient.async_request` 的异步请求引擎与全套 `async_*` 方法）

> **兼容性红线**：`configs/ib.yaml` 保留原有全部 40 个 `rest_paths` 键名及原有 7 个 `wss_paths` 键（满足既有 `TestRestPaths` 与 `test_wss_paths_count` 契约），新增官方路径统一追加至 `_shared_rest_paths`；`IbWebRequestData` 新增 `_put` 支持 `PUT` 请求动词（用于 `/fyi/disclaimer/*`、`/fyi/notifications/*`、`/iserver/account/allocation/group` 等官方端点）。

---

## 三、原子任务拆解与执行记录

| 编号 | 模块范围 | 核心内容 | 状态 | Commit |
| :--- | :--- | :--- | :---: | :---: |
| `API-01` | `configs/ib.yaml`, `runtime/feed.py`, `runtime/mixins/{session,contract,market_data}_mixin.py`, `tests/test_api_session_contract_market.py` | 补齐 `ib.yaml` 官方 REST 路径目录、在 `IbWebRequestData` 增加 `_put`/`_patch` 支持，实现 `SessionMixin`、`ContractMixin`、`MarketDataMixin` 并完成单测覆盖（`360 passed`）。 | 已完成 | `62484ef` |
| `API-02` | `runtime/mixins/order_mixin.py`, `runtime/feed.py`, `tests/test_api_orders_advanced.py` | 实现 `modify_order`/`amend_order`、`preview_order`/`whatif_order`、`reply_order_question`、`respond_server_prompt`、`suppress_messages`、`reset_suppressed_messages`，扩展 `_build_order_payload` 支持 `conidex`、`cashQty`、`fxQty`/`isCcyConv`、`TRAIL`、`parentId`、`strategy` 等高级订单参数并补齐单测（`364 passed`）。 | 已完成 | `761b193` |
| `API-03` | `runtime/mixins/portfolio_mixin.py`, `runtime/feed.py`, `tests/test_api_portfolio_and_pa.py` | 实现经纪账户管理、分区 PnL、账户分项摘要、子账户分页、Ledger 分类账、资产配置、`portfolio2` 近实时持仓、按 `conid` 持仓、组合持仓、缓存失效及 `/pa/*` 绩效与交易流水接口并补齐单测（`367 passed`）。 | 已完成 | `c0e1a59` |
| `API-04` | `runtime/mixins/scanner_alerts_mixin.py`, `runtime/feed.py`, `tests/test_api_scanner_alerts_fyi_gw.py` | 实现 IServer/HMDS 扫描器、价格预警、自选股 CRUD、FYI 通知/免责声明/投递设置、FA 分配组与预设、`/gw/api/v1/*` 账户与资金指令接口并补齐单测（`371 passed`）。 | 已完成 | `1c61403` |
| `API-05` | `runtime/mixins/async_mixin.py`, `runtime/feed.py`, `runtime/__init__.py`, `runtime/stream.py`, `tests/test_api_async_and_ws_channels.py` | 实现 `async_request`、`async_callback` 及全套 `async_*` 异步方法，新增 `IbWebRequestDataOption`/`IbWebRequestDataForex` 与扩展 `Capability`，完善 WebSocket `umd`/`sbd`/`ubd`/`smh`/`umh`/`uor`/`upl`/`utr`、`session` 握手及 `act`/`sts`/`ntf`/`blt` 推送分发并补齐单测（`376 passed`）。 | 已完成 | `92d6dfe` |
| `API-06` | `README.md`, `docs/index.md`, `docs/迭代计划/03-官方API接口对标与全量补全迭代计划/01-官方API接口对标与全量补全迭代计划.md` | 同步中英文文档接口说明，回填全部原子提交哈希，执行全量回归校验（`376 passed, 0 warnings`）并更新记忆。 | 已完成 | 见本提交 |
