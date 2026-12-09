# clash-config

Clash Verge Rev 的 Merge（全局扩展）配置文件备份。

## Merge.yaml 变更记录

### 2026-12-09

- **规则集名称去掉 `geosite-` 前缀**：37 个 `geosite-<分类>` 改为与 MetaCubeX 分类同名的 `<分类>`
  （`youtube` → `youtube`、`category-ai-!cn` → `category-ai-!cn`），`rules` 中的 `RULE-SET` 引用同步修改。
  `geoip-private` / `geoip-telegram` / `geoip-cn` **保留前缀**：`geoip-private`、`geoip-cn` 与 geosite 的 `private`、`cn` 同名，
  provider 名必须唯一，保留前缀才能区分域名集与 IP 集。
- **下载地址改走国内可直连镜像**：`raw.githubusercontent.com` 全部替换为 `https://gh-proxy.com/https://raw.githubusercontent.com/...`。
  选前缀式镜像的原因是原 URL 原样保留，`category-ai-!cn`、`category-dev@cn` 这类含 `!`/`@` 的路径无需转义。
  `anti-ad` 仍用 `https://anti-ad.net/mihomo.mrs`（本身国内可直连，无需代理）。
- 别名仍为 `geosite` / `geoip`（`&geosite`、`&geoip`），与 provider 名无关。

### 2026-11-05

- **改用 MRS 规则集，不再常驻 geo 数据库**：删除 `geodata-mode`、`geox-url`、`geo-auto-update`、`geo-update-interval`，
  `rules` 中全部 37 条 `GEOSITE,<分类>,<策略>` 改为 `RULE-SET,<分类>,<策略>`，
  `GEOIP,private` / `GEOIP,telegram` / `GEOIP,CN` 改为 `RULE-SET,geoip-private` / `geoip-telegram` / `geoip-cn`（保留 `no-resolve`）。
- **原因**：`GEOSITE` 关键字要求把 `geosite.dat`（约 4.4 MB）整体载入内存；改成按需下载、按需解码的 `.mrs` 后，
  37 个分类合计约 600 KB，且未被命中的分类不占常驻内存。实测常驻内存从 65.8 MB 降到 35.5 MB。
- **数据源统一为 MetaCubeX `meta` 分支**：`geo/{geosite,geoip}/<分类>.mrs`，
  `format: mrs` + `behavior: domain`（geosite）/ `ipcidr`（geoip）。规则顺序、策略组名称与原先完全一致。

### 2026-11-04

- **策略组名称去除 emoji**：各策略组已配置 `icon`，名称中的 emoji 与图标重复，故全部移除（如 `📖 学术资源` → `学术资源`、`Ⓜ️ Microsoft` → `Microsoft`）。
  `rules`、各组的 `proxies`、`default-selected` 中的引用同步改名。
- **地区组 `filter` 保留 emoji**：`香港` / `台湾` / `日本` / `新加坡` / `美国` 的过滤正则中的国旗（如 `🇭🇰`）用于匹配订阅节点名称，不属于策略组名称，未改动。
- **图标调整**：`学术资源` 改用出版社图标（Elsevier），`科研工具` 改用维基百科图标。

### 2026-11-03

| 项 | 旧值 | 新值 |
| --- | --- | --- |
| `dns.fake-ip-range6` | `fdfe:dcba:9876::1/64` | `2001:2::0/64` |
| `proxy-groups` 共用模板 `&auto.interval` | `1800` | `3600` |

- **`dns.fake-ip-range6`**：IPv6 fake-ip 网段改为 `2001:2::/64`。
- **`proxy-groups` 中 `&auto` 锚点的 `interval`**：`url-test` 健康检查间隔 30min → 60min。
  影响 🇭🇰 香港 / 🇨🇳 台湾 / 🇯🇵 日本 / 🇸🇬 新加坡 / 🇺🇸 美国 / ⚡ 自动选择 共 6 个组；
  `故障转移`（fallback，`interval: 600`）不受影响。
- 其余内容（`rules`、`nameserver-policy`、各业务策略组、`exclude-filter`）未改动。

> 本地文件由 Clash Verge Rev 以 CRLF 保存，仓库内统一为 LF。

## 自动同步（第三版：按用途直接替换）

唯一日常配置源是 `Merge.yaml`。提交到 `main` 后，GitHub Actions 自动生成并提交 `Merge.json`、`Shadowrocket.conf` 和 `conversion-report.json`。原来的 Clash YAML 不修改，JSON 是其完整解析结果。

小火箭版直接使用维护者发布的兼容规则集，以用途相近为准。绝大多数分类按同名规则直接转换；少数分类在映射文件里改用更精简或更完整的规则集，个别没有现成集合的服务补充主要域名。**MRS 规则集不下载二进制，而是按同名分类拉取 MetaCubeX 的 `classical/<分类>.list` 文本并转成小火箭规则**（有限正则展开，无法展开的 `DOMAIN-REGEX` 在报告中列出）。

MetaCubeX 与 blackmatrix7 的 `raw.githubusercontent.com` 链接在生成时统一加 `https://gh-proxy.com/` 前缀，便于国内直连；`anti-ad.net` 本身可直连，不加前缀。脚本解析时两种形式都认，前缀缺失也能识别分类。

### 使用与更新

1. 将包内文件按原目录结构上传到仓库，尤其 `.github/workflows/yaml-to-json.yml`。
2. 在 Actions 中查看 `Sync client configurations`，也可用 `Run workflow` 手动运行。
3. 在小火箭单独导入节点订阅，再下载并启用下面的远程配置，使用配置模式：

`https://raw.githubusercontent.com/tripper-kevin/clash-config/main/Shadowrocket.conf`

GitHub 更新配置后，手机需更新远程配置。现成规则集使用维护者的实时链接；手机更新规则集后即可获取新版内容。生成时检查链接可下载、规则非空、规则类型可识别，并在报告中记录校验条数与摘要。

### 分流安排

- 保留原配置的业务分组与规则顺序；国内游戏资源仍先直连，随后匹配游戏平台。
- AI 直接用 MetaCubeX 的 `category-ai-!cn` 分类。
- 开发用 `category-dev`，前面依次叠加 GitHub Copilot、Cursor、GitHub、Hugging Face、Atlassian、SourceForge，国内部分（`category-dev@cn`）先直连。
- 国内学术用 `category-scholar-cn`；国际学术用 `category-scholar-!cn`；维基百科、Sci-Hub、Z-Library 与本地学术工具集单列。
- 海外社交与通信分别用 `category-social-media-!cn` 与 `category-communication`，Telegram 另加 IP 段。
- 中国域名用 ChinaMaxNoIP，随后保留 `GEOIP,CN,DIRECT,no-resolve`（`geoip-cn` 是国家码，转成小火箭原生 GEOIP 规则），最终出口仍按“其他”组。
- 同一规则和同一出口的重复项自动合并。

### 维护入口

`scripts/shadowrocket-rule-map.json` 的每项包含：

- `urls`：直接引用的远程 RULE-SET，可写多个。
- `rules`：补充的域名规则，不附出口；生成时沿用 YAML 对应策略。
- `note`：用途说明。

映射是可选的：MRS 规则集默认按 MetaCubeX 同名分类转换（provider `cn` → 分类 `cn`），只有需要偏离同名规则时才加键。目前只有三项：

- `cn`：改用 blackmatrix7 的 ChinaMaxNoIP 精简版，避免 11 万条全量 `cn`。
- `geoip:private`：改用 Lan 规则集。
- `geoip:telegram`：改用 Telegram 完整规则并交给通信社交分组。

`geoip` 分类若是两字母国家码（如 `geoip-cn`），直接转成小火箭原生 `GEOIP,<CC>`，保留 `no-resolve`。以后新增未映射的分类，构建会提示补充映射，不会静默丢掉。`scripts/**` 与测试、工作流变更同样触发生成。

### 平台处理

Windows 的 `PROCESS-NAME` 不写入 iPhone 配置，这是当前唯一按平台省略的规则类型。DNS 使用阿里/腾讯 DoH 基础配置，校园网内部解析可按需在小火箭另行适配。Clash 的 fake-ip、DNS 策略以及部分检测参数不移植；详细项在报告中。策略组保留 select/url-test/fallback 与名称筛选，超时从毫秒转为秒。节点需在小火箭单独导入。

脚本做了自动校验和转换测试，未做小火箭真机测试。固定节点需要在手动分组选择具体节点，并留意客户端“测试并选择最快服务器”选项。

### 工作流与本地运行

工作流需要仓库 contents: write 权限，使用 GitHub 自动令牌，无需个人访问令牌。分支保护若禁止机器人提交，则需改用 PR。推送冲突会从最新 main 重新生成后重试，避免把旧 YAML 的产物推到新版本上。

```sh
python -m pip install PyYAML==6.0.2
python -m unittest discover -s tests -v
python scripts/sync_configs.py
```

旧版 `shadowrocket-rules/*.list` 已停用，可以删除；工作流下次成功生成也会清理。目录里的 README 仅用于记录迁移。

### 规则来源

- [blackmatrix7/ios_rule_script 的 Shadowrocket 分类](https://github.com/blackmatrix7/ios_rule_script/tree/master/rule/Shadowrocket)
- [anti-ad 的 Surge 文本规则](https://anti-ad.net/surge.txt)
- [MetaCubeX meta-rules-dat 的 classical 文本规则](https://github.com/MetaCubeX/meta-rules-dat/tree/meta/geo/geosite/classical)，按 MRS 分类同名转换
- 部分服务主要域名最初参照原配置所用的公开域名清单整理为静态补充。

### 当前映射明细

「远程」＝小火箭直接引用 MetaCubeX `classical/<分类>.list` 的 RULE-SET；「内联」＝规则较少或含可展开正则，生成时写入配置正文。

| `Merge.yaml` 规则集 | 小火箭规则来源 | 处理 |
| --- | --- | --- |
| `private` | MetaCubeX `private` | 内联 |
| `geoip-private` | blackmatrix7 Lan | 远程 |
| `anti-ad` | anti-ad `surge.txt` | 远程 |
| `youtube` | 同名 MetaCubeX | 远程 |
| `google` | 同名 MetaCubeX | 内联 |
| `wikimedia` | 同名 MetaCubeX | 远程 |
| `sci-hub` | 同名 MetaCubeX | 远程 |
| `z-library` | 同名 MetaCubeX | 远程 |
| `academic-tools` | 本地 `AcademicTools.yaml` | 内联 |
| `category-scholar-cn` | 同名 MetaCubeX | 远程 |
| `category-scholar-!cn` | 同名 MetaCubeX | 远程 |
| `category-dev@cn` | 同名 MetaCubeX | 远程 |
| `github-copilot` | 同名 MetaCubeX | 远程 |
| `cursor` | 同名 MetaCubeX | 远程 |
| `github` | 同名 MetaCubeX | 远程 |
| `huggingface` | 同名 MetaCubeX | 远程 |
| `atlassian` | 同名 MetaCubeX | 远程 |
| `sourceforge` | 同名 MetaCubeX | 远程 |
| `category-dev` | 同名 MetaCubeX | 内联 |
| `category-ai-!cn` | 同名 MetaCubeX | 内联 |
| `category-games@cn` | 同名 MetaCubeX | 内联 |
| `category-games-!cn` | 同名 MetaCubeX | 内联（展开 1 条正则） |
| `netflix` | 同名 MetaCubeX | 内联 |
| `disney@cn` | 同名 MetaCubeX | 远程 |
| `disney` | 同名 MetaCubeX | 内联（展开 1 条正则） |
| `hbo` | 同名 MetaCubeX | 远程 |
| `primevideo@cn` | 同名 MetaCubeX | 远程 |
| `primevideo` | 同名 MetaCubeX | 远程 |
| `tiktok` | 同名 MetaCubeX | 远程 |
| `bahamut` | 同名 MetaCubeX | 远程 |
| `spotify` | 同名 MetaCubeX | 远程 |
| `twitch` | 同名 MetaCubeX | 远程 |
| `reddit` | 同名 MetaCubeX | 远程 |
| `pinterest` | 同名 MetaCubeX | 远程 |
| `snap` | 同名 MetaCubeX | 远程 |
| `category-social-media-!cn` | 同名 MetaCubeX | 远程 |
| `category-communication` | 同名 MetaCubeX | 远程 |
| `microsoft` | 同名 MetaCubeX | 远程 |
| `apple` | 同名 MetaCubeX | 远程 |
| `cn` | blackmatrix7 ChinaMaxNoIP | 远程（精简版，完整 `cn` 超 11 万条） |
| `geoip-telegram` | blackmatrix7 Telegram | 远程 |
| `geoip-cn` | 无 | 转成小火箭原生 `GEOIP,CN,no-resolve` |
