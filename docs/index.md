# Interactive Brokers Web API Documentation

## English

`bt_api_ib_web` provides direct Client Portal feeds and typed containers for IB stocks (`STK`), futures (`FUT`), options (`OPT`), and forex (`CASH`). `PluginLoader` explicitly registers `IB_WEB___STK`, `IB_WEB___FUT`, `IB_WEB___OPT`, and `IB_WEB___CASH` by calling `register_plugin(registry)`.

TLS certificate verification is enabled by default (`verify_ssl=True`). For local self-signed Client Portal Gateways, pass `verify_ssl=False` or set `IB_WEB_VERIFY_SSL=false`.

Package-level projections (`bt_api_ib_web.containers`) include `IbAccountData`, `IbBarData`, `IbContract`, `IbGreeksData`, `IbOrderBookData`, `IbOrderData`, `IbPnlData`, `IbPositionData`, `IbScannerItemData`, `IbSymbolData`, `IbTickerData`, `IbTradeData`, and `IbWhatIfData` (with opt-in `as_container=True`). Direct feeds (`IbWebRequestDataStock`, `IbWebRequestDataFuture`, `IbWebRequestDataOption`, `IbWebRequestDataForex`) expose full official IBKR Web API v1.0 domain mixins (Session & OAuth, Contracts/SecDef/FX, MarketData & HMDS, Orders/Modify/What-If/Combos/Algos, Portfolio/Ledger/PortfolioAnalyst, Scanners/Alerts/Watchlists/FYIs/FA/`/gw/api/v1/*`, and `async_*` queue methods) plus full Client Portal WebSocket channels (`smd`/`umd`, `sbd`/`ubd`, `smh`/`umh`, `sor`/`uor`, `spl`/`upl`, `str`/`utr`).

The legacy `IbWebGatewayAdapter` implementation and export have been removed. This package does not create ServiceHost MarketHub or complete `AccountObservation` projections, or claim a managed service integration. Live managed writes must go through `ServiceExecutionSession` and service-v2 after host integration.

See the README for requirements and supported projection details.

## 中文

`bt_api_ib_web` 提供 IB 股票（`STK`）、期货（`FUT`）、期权（`OPT`）与外汇（`CASH`）的 Client Portal 直连 feed 与全套类型化容器。`PluginLoader` 通过显式调用 `register_plugin(registry)` 注册 `IB_WEB___STK`、`IB_WEB___FUT`、`IB_WEB___OPT` 与 `IB_WEB___CASH` 四类路由。

默认启用 TLS 证书校验（`verify_ssl=True`）；若连接使用自签名证书的本地 Client Portal Gateway，可显式传入 `verify_ssl=False` 或配置 `IB_WEB_VERIFY_SSL=false`。

包级投影包含账户余额字段、Client Portal 持仓别名、含 topic `conid` 的行情字段（`84`/`85`/`86`/`88`/`31`/`87`/`7059`/`70`/`71`/`7291`/`_updated`）、Client Portal 原生历史 K 线/订单/成交容器，以及包含期货乘数和到期日的直连合约搜索/详情。直连 Feed（`IbWebRequestDataStock`、`IbWebRequestDataFuture`、`IbWebRequestDataOption`、`IbWebRequestDataForex`）同时按业务域提供完整官方 IBKR Web API v1.0 同步与 `async_*` 异步方法（会话与 OAuth、合约/期权链/汇率、快照与 HMDS 历史行情、改单/What-If 试算/组合单/算法单、多币种账本/近实时持仓/PortfolioAnalyst、扫描器/预警/自选股/FYI/FA 分配/`/gw/api/v1/*` 账户管理）及完整 WebSocket 实时频道（`smd`/`umd`、`sbd`/`ubd` 深度、`smh`/`umh` 历史流、`sor`/`uor`、`spl`/`upl`、`str`/`utr`）。

旧 `IbWebGatewayAdapter` 实现和导出已移除。当前包不构造 ServiceHost MarketHub 或完整 `AccountObservation` 投影，也不代表托管服务集成已经完成。宿主集成后，托管实盘写操作应经由 `ServiceExecutionSession` 和 service-v2。

要求和投影边界见 README。
