# Interactive Brokers Web API

Interactive Brokers Web API plugin for bt_api, supporting direct Client Portal feeds and typed projections for stocks (`STK`), futures (`FUT`), options (`OPT`), and forex (`CASH`).

[![PyPI Version](https://img.shields.io/pypi/v/bt_api_ib_web.svg)](https://pypi.org/project/bt_api_ib_web/)
[![Python Versions](https://img.shields.io/pypi/pyversions/bt_api_ib_web.svg)](https://pypi.org/project/bt_api_ib_web/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](https://opensource.org/licenses/MIT)
[![CI](https://github.com/cloudQuant/bt_api_ib_web/actions/workflows/ci.yml/badge.svg)](https://github.com/cloudQuant/bt_api_ib_web)
[![Docs](https://readthedocs.org/projects/bt-api-ib-web/badge/?version=latest)](https://bt-api-ib-web.readthedocs.io/)

---

## English | [中文](#中文)

### Overview

This package provides direct Interactive Brokers Client Portal REST/WebSocket request feeds and typed data containers for the [bt_api](https://github.com/cloudQuant/bt_api_py) framework. `PluginLoader` explicitly calls `register_plugin(registry)` to register the stock (`IB_WEB___STK`), futures (`IB_WEB___FUT`), options (`IB_WEB___OPT`), and forex (`IB_WEB___CASH`) feeds; importing the package alone does not mutate a registry.

TLS certificate verification is enabled by default (`verify_ssl=True`). When connecting to a local Client Portal Gateway that uses a self-signed certificate, explicitly pass `verify_ssl=False` or set `IB_WEB_VERIFY_SSL=false`.

### Direct projections & Official Web API Coverage

- **Full Official REST & Async Surface (`runtime/mixins/`)**: Modeled on `bt_api_okx` and `bt_api_binance`, `IbWebRequestData` (and asset feeds `IbWebRequestDataStock`, `IbWebRequestDataFuture`, `IbWebRequestDataOption`, `IbWebRequestDataForex`) mounts 7 domain mixins covering Session & OAuth 1.0a/2.0, Contracts/SecDef/FX, MarketData & HMDS, Orders/Modify/What-If/Combos/Algos, Portfolio/Ledger/v2 Positions/PortfolioAnalyst (`/pa/*`), Scanners/Alerts/Watchlists/FYIs/FA Allocation/`/gw/api/v1/*` Account Management, and `AsyncFeedMixin` (`async_*` queue methods).
- **Full WebSocket Channels (`runtime/stream.py`)**: Market data (`smd+`/`umd+`, including `conid@EXCHANGE`), Level II deep book (`sbd+`/`ubd+`), streaming historical bars (`smh+`/`umh+`), live orders/PnL/trades (`sor`/`uor+`, `spl`/`upl+`, `str`/`utr`), optional `{"session": ...}` handshake, and `act`/`sts`/`ntf`/`blt` system routing.
- **Complete `bt_api_base` & Domain Containers (`bt_api_ib_web.containers`)**: Provides `IbAccountData`, `IbBarData`, `IbContract` (with `from_api_payload`), `IbGreeksData`, `IbOrderBookData`, `IbOrderData`, `IbPnlData`, `IbPositionData`, `IbScannerItemData`, `IbSymbolData`, `IbTickerData`, `IbTradeData`, and `IbWhatIfData`, with opt-in `as_container=True` on query methods.
- Account balance projection preserves `AvailableFunds` when its value is zero, derives available funds from equity less initial margin when the field is absent, and resolves nested summary currencies.
- Position projection normalizes Client Portal aliases, keeps signed size, absolute volume, and long/short direction, and omits mark-price fields when no market price is present.
- Market projection maps Client Portal fields 84, 85, 86, 88, 31, 87, 7059, 70, 71, 7291, and `_updated`, strips quote status prefixes (`C`/`H`), and extracts the contract ID from an `smd` topic.
- Historical bar, order, and trade containers accept both TWS-style and Client Portal native keys (`t`/`o`/`h`/`l`/`c`/`v`, `cOID`/`order_ref`, `B`/`S` execution sides).
- Contract search and details include contract ID, tick size, local symbol, currency, and futures multiplier and expiry when IB returns those fields.

These projections are available to direct feed consumers. They do not create a ServiceHost MarketHub stream or a complete `AccountObservation`. The legacy `IbWebGatewayAdapter` implementation and export have been removed. Managed live writes must use `ServiceExecutionSession` through service-v2 after the provider is integrated with that host.

### Requirements

- Python 3.11+
- `bt_api_base >= 0.15, < 1.0`
- `requests >= 2.31`
- `websocket-client >= 1.7`

### Installation

```bash
pip install bt_api_ib_web
```

Or install from source:

```bash
git clone https://github.com/cloudQuant/bt_api_ib_web
cd bt_api_ib_web
pip install -e .
```

Live API calls require an accessible, authenticated IB Client Portal Gateway and the required account permissions. Local projection code does not establish a broker session.

### Architecture

```text
bt_api_ib_web/
├── src/bt_api_ib_web/
│   ├── plugin.py              # Explicit feed registration
│   ├── runtime/
│   │   ├── feed.py            # Stock/Future/Option/Forex request feeds
│   │   ├── mixins/            # Domain REST & async_* mixins
│   │   └── stream.py          # Market, depth, history, and account streams
│   ├── containers/            # Typed IB Web projections
│   └── configs/               # Unified ib.yaml configuration
├── tests/
└── docs/
    └── index.md
```

### Online Documentation

| Resource | Link |
|----------|------|
| English Docs | https://bt-api-ib-web.readthedocs.io/ |
| Chinese Docs | https://bt-api-ib-web.readthedocs.io/zh/latest/ |
| GitHub Repository | https://github.com/cloudQuant/bt_api_ib_web |
| Issue Tracker | https://github.com/cloudQuant/bt_api_ib_web/issues |

### License

MIT License - see [LICENSE](LICENSE) for details.

### Support

- Report bugs via [GitHub Issues](https://github.com/cloudQuant/bt_api_ib_web/issues)
- Email: yunjinqi@gmail.com

---

## 中文

### 概述

本包为 [bt_api](https://github.com/cloudQuant/bt_api_py) 框架提供 Interactive Brokers Client Portal REST/WebSocket 直连 feed 和类型化数据容器。`PluginLoader` 会显式调用 `register_plugin(registry)` 注册股票（`IB_WEB___STK`）、期货（`IB_WEB___FUT`）、期权（`IB_WEB___OPT`）与外汇（`IB_WEB___CASH`）四类 feed；单独导入包不会修改注册表。

默认启用 TLS 证书校验（`verify_ssl=True`）。连接使用自签名证书的本地 Client Portal Gateway 时，请显式传入 `verify_ssl=False` 或设置环境变量 `IB_WEB_VERIFY_SSL=false`。

### 直连投影与官方全量 API 覆盖

- **官方全量 REST 与异步接口（`runtime/mixins/`）**：参考 `bt_api_okx` 与 `bt_api_binance` 的业务域 Mixin 架构，`IbWebRequestData`（及 `IbWebRequestDataStock`、`IbWebRequestDataFuture`、`IbWebRequestDataOption`、`IbWebRequestDataForex`）完整覆盖会话与 OAuth 1.0a/2.0、合约/期权链/交易规则/汇率、多合约快照与 HMDS 历史行情、改单 `modify_order`/试算 `preview_order`/组合单 `conidex`/金额单 `cashQty`/算法单、多币种账本 Ledger/`portfolio2` 近实时持仓/PortfolioAnalyst（`/pa/*`）、市场扫描器/价格预警/自选股/FYI 通知/FA 分配/`/gw/api/v1/*` 账户管理，以及全套 `async_*` 非阻塞队列接口。
- **完整 WebSocket 实时频道（`runtime/stream.py`）**：支持行情订阅与退订（`smd+`/`umd+`，含 `conid@EXCHANGE`）、二级深度账本（`sbd+`/`ubd+`）、流式历史 K 线（`smh+`/`umh+`）、订单/盈亏/成交实时推送与退订（`sor`/`uor+`、`spl`/`upl+`、`str`/`utr`）、非浏览器会话 `{"session": ...}` 握手以及 `act`/`sts`/`ntf`/`blt` 系统消息路由。
- **全套标准与领域数据容器（`bt_api_ib_web.containers`）**：提供 `IbAccountData`、`IbBarData`、`IbContract`（含 `from_api_payload`）、`IbGreeksData`、`IbOrderBookData`、`IbOrderData`、`IbPnlData`、`IbPositionData`、`IbScannerItemData`、`IbSymbolData`、`IbTickerData`、`IbTradeData` 与 `IbWhatIfData`，并在核心查询接口支持 `as_container=True` 容器化返回。
- 账户余额投影在 `AvailableFunds` 为零时保留零值；字段缺失时使用权益减初始保证金推导可用资金，并支持从嵌套摘要结构解析币种。
- 持仓投影归一化 Client Portal 字段别名，保留带符号 size、绝对值 volume 和多空方向，且在源数据未提供市价时不注入虚假零市价。
- 行情投影映射 Client Portal 字段 84、85、86、88、31、87、7059、70、71、7291 与 `_updated`，自动剥离行情状态前缀（`C`/`H`），并可从 `smd` topic 解析合约 ID。
- 历史 K 线、订单与成交容器同时兼容 TWS 风格字段与 Client Portal 原生字段（`t`/`o`/`h`/`l`/`c`/`v`、`cOID`/`order_ref`、`B`/`S` 成交方向）。
- 合约搜索和详情可提供合约 ID、最小跳动、local symbol、币种，以及 IB 返回的期货乘数和到期日。

这些投影供直连 feed 使用者调用，不会创建 ServiceHost MarketHub 行情流，也不是完整的 `AccountObservation`。旧 `IbWebGatewayAdapter` 实现和导出已移除。provider 完成宿主集成后，托管实盘写操作必须通过 service-v2 的 `ServiceExecutionSession`。

### 系统要求

- Python 3.11+
- `bt_api_base >= 0.15, < 1.0`
- `requests >= 2.31`
- `websocket-client >= 1.7`

### 安装

```bash
pip install bt_api_ib_web
```

或从源码安装：

```bash
git clone https://github.com/cloudQuant/bt_api_ib_web
cd bt_api_ib_web
pip install -e .
```

实盘调用需要可访问并已认证的 IB Client Portal Gateway，以及对应账户权限。本地投影代码本身不会建立券商会话。

### 在线文档

| 资源 | Link |
|------|------|
| 英文文档 | https://bt-api-ib-web.readthedocs.io/ |
| 中文文档 | https://bt-api-ib-web.readthedocs.io/zh/latest/ |
| GitHub 仓库 | https://github.com/cloudQuant/bt_api_ib_web |
| 问题反馈 | https://github.com/cloudQuant/bt_api_ib_web/issues |

### 许可证

MIT 许可证 - 详见 [LICENSE](LICENSE)。

### 技术支持

- 通过 [GitHub Issues](https://github.com/cloudQuant/bt_api_ib_web/issues) 反馈问题
- 邮箱：yunjinqi@gmail.com

## Provider role and integration boundary

`plugin.py` advertises `IB_WEB___STK`, `IB_WEB___FUT`, `IB_WEB___OPT`, and `IB_WEB___CASH` and registers request feeds, typed exchange-data projections, and balance handlers; it does not register `bt_api` stream handlers. This package owns direct IB Client Portal access and projections, not a complete ServiceHost MarketHub stream, `AccountObservation`, or managed write integration. `bt_api_base` supplies the shared plugin protocol and registry; Backtrader owns strategy and backtest logic. Managed writes require provider integration through service-v2 and `ServiceExecutionSession`. See [Trading system architecture](https://github.com/cloudQuant/backtrader/blob/dev/docs/TRADING_SYSTEM_ARCHITECTURE.md).

## 提供方职责与集成边界

`plugin.py` 列出 `IB_WEB___STK`、`IB_WEB___FUT`、`IB_WEB___OPT` 和 `IB_WEB___CASH`，并注册请求 Feed、类型化交易所数据投影及余额处理器；它没有注册 `bt_api` 流处理器。本包负责直接访问 IB Client Portal 并生成数据投影，不提供完整的 ServiceHost MarketHub 行情流、`AccountObservation` 或托管写入集成。`bt_api_base` 提供共享插件协议和注册表；Backtrader 负责策略与回测逻辑。托管写操作还需通过 service-v2 和 `ServiceExecutionSession` 完成 provider 集成。架构说明：[Trading system architecture](https://github.com/cloudQuant/backtrader/blob/dev/docs/TRADING_SYSTEM_ARCHITECTURE.md)。
